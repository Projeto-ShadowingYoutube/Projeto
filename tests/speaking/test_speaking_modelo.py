"""Modelo de fala do Vosk: download em segundo plano (retomada, troca de fonte, SHA-256, nova tentativa) e o andamento
da bateria mostrado na tela enquanto ela processa."""
import hashlib
import io
import os
import time
import zipfile

import pytest

from app import config
from app.services import alinhamento, speaking_processamento, speaking_transcricao

# Guardadas antes de o vosk_falso trocar iniciar_download por um "não faz nada".
INICIAR_DOWNLOAD = alinhamento.iniciar_download


def zip_do_modelo() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as pacote:
        pacote.writestr(f"{alinhamento.MODELO_VOSK}/README", "modelo de teste")
        # Bytes aleatórios, sem compressão: o zip tem vários pedaços de download (dá para cair ou ficar lento no meio).
        pacote.writestr(f"{alinhamento.MODELO_VOSK}/am/final.mdl", os.urandom(300_000), zipfile.ZIP_STORED)
    return buffer.getvalue()


class RespostaFalsa:
    def __init__(self, dados: bytes, status: int = 200, erro: Exception | None = None):
        self.dados, self.status_code, self.erro = dados, status, erro

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def iter_content(self, tamanho):
        for i in range(0, len(self.dados), tamanho):
            yield self.dados[i:i + tamanho]
        if self.erro:
            raise self.erro


@pytest.fixture()
def fontes(monkeypatch):
    """Duas fontes falsas do mesmo zip. fontes.comportamento[url] = "ok" | "falha" | "trava_no_meio";
    fontes.pedidos guarda (url, Range) de cada pedido."""
    dados = zip_do_modelo()
    monkeypatch.setattr(alinhamento, "FONTES_MODELO_VOSK", ["https://oficial/m.zip", "https://espelho/m.zip"])
    monkeypatch.setattr(alinhamento, "SHA256_MODELO_VOSK", hashlib.sha256(dados).hexdigest())
    monkeypatch.setattr(alinhamento, "TAMANHO_MODELO_VOSK", len(dados))

    class Fontes:
        comportamento = {"https://oficial/m.zip": "ok", "https://espelho/m.zip": "ok"}
        pedidos = []

    def get(url, stream, timeout, headers):
        Fontes.pedidos.append((url, headers.get("Range")))
        modo = Fontes.comportamento[url]
        inicio = int(headers["Range"].split("=")[1].rstrip("-")) if headers.get("Range") else 0
        if modo == "falha":
            return RespostaFalsa(b"", status=503)
        if modo == "trava_no_meio":
            return RespostaFalsa(dados[inicio:len(dados) // 2], erro=ConnectionError("conexão caiu"))
        return RespostaFalsa(dados[inicio:], status=206 if inicio else 200)

    monkeypatch.setattr(alinhamento.requests, "get", get)
    Fontes.dados = dados
    return Fontes


def pasta_do_modelo():
    return config.PASTA_MODELOS / alinhamento.MODELO_VOSK


def test_baixa_confere_e_extrai_sem_deixar_sobras(fontes):
    alinhamento._baixar_modelo()
    assert (pasta_do_modelo() / "README").read_text() == "modelo de teste"
    assert sorted(p.name for p in config.PASTA_MODELOS.iterdir()) == [alinhamento.MODELO_VOSK]
    assert alinhamento.estado_do_modelo()["estado"] == "pronto"


def test_fonte_que_falha_passa_para_o_espelho(fontes):
    fontes.comportamento["https://oficial/m.zip"] = "falha"
    alinhamento._baixar_modelo()
    assert pasta_do_modelo().exists()
    assert [url for url, _ in fontes.pedidos] == ["https://oficial/m.zip", "https://espelho/m.zip"]


def test_conexao_que_cai_no_meio_continua_de_onde_parou_no_espelho(fontes):
    fontes.comportamento["https://oficial/m.zip"] = "trava_no_meio"
    alinhamento._baixar_modelo()
    assert pasta_do_modelo().exists()
    assert fontes.pedidos[1] == ("https://espelho/m.zip", f"bytes={len(fontes.dados) // 2}-")


def test_fonte_lenta_demais_passa_para_o_espelho(fontes, monkeypatch):
    monkeypatch.setattr(alinhamento, "JANELA_VELOCIDADE", 0)  # mede a cada pedaço
    monkeypatch.setattr(alinhamento, "VELOCIDADE_MINIMA", float("inf"))  # qualquer velocidade é lenta
    alinhamento._baixar_modelo()
    assert pasta_do_modelo().exists()
    url, faixa = fontes.pedidos[-1]
    assert url == "https://espelho/m.zip" and faixa is not None  # continuou do que a fonte lenta já tinha baixado


def test_arquivo_que_nao_confere_com_o_sha256_e_descartado(fontes, monkeypatch):
    monkeypatch.setattr(alinhamento, "SHA256_MODELO_VOSK", "0" * 64)
    with pytest.raises(RuntimeError, match="SHA-256"):
        alinhamento._baixar_modelo()
    assert not pasta_do_modelo().exists()
    assert not (config.PASTA_MODELOS / f"{alinhamento.MODELO_VOSK}.zip.part").exists()


def test_todas_as_fontes_falhando_vira_falha_e_tenta_de_novo_depois_da_espera(fontes, monkeypatch):
    monkeypatch.setattr(alinhamento, "_download_falhou_em", None)
    monkeypatch.setattr(alinhamento, "_download_thread", None)
    monkeypatch.setattr(alinhamento, "_download", dict(alinhamento._download, estado="parado", baixado=0))
    fontes.comportamento = {url: "falha" for url in fontes.comportamento}

    INICIAR_DOWNLOAD()
    alinhamento._download_thread.join(5)
    assert alinhamento.estado_do_modelo()["estado"] == "falhou"

    INICIAR_DOWNLOAD()  # dentro da espera: não tenta de novo
    assert len(fontes.pedidos) == 2

    fontes.comportamento = {url: "ok" for url in fontes.comportamento}
    monkeypatch.setattr(alinhamento, "_download_falhou_em", time.monotonic() - alinhamento.ESPERA_APOS_FALHA - 1)
    INICIAR_DOWNLOAD()
    alinhamento._download_thread.join(5)
    assert alinhamento.estado_do_modelo()["estado"] == "pronto"


# --- Espera pelo modelo na transcrição ---

def test_esperar_modelo_sem_download_em_andamento_desiste_na_hora(vosk_falso, monkeypatch):
    vosk_falso.indisponivel = True
    monkeypatch.setattr(alinhamento, "estado_do_modelo", lambda: {"estado": "falhou", "percentual": 0})
    with pytest.raises(speaking_transcricao.TranscricaoIndisponivel):
        speaking_transcricao.esperar_modelo()


def test_esperar_modelo_acompanha_o_download_ate_ficar_pronto(vosk_falso, monkeypatch):
    vosk_falso.indisponivel = True
    estados = iter([{"estado": "baixando", "percentual": 30}, {"estado": "baixando", "percentual": 80}])

    def estado():
        try:
            return next(estados)
        except StopIteration:
            vosk_falso.indisponivel = False
            return {"estado": "pronto", "percentual": 100}

    monkeypatch.setattr(alinhamento, "estado_do_modelo", estado)
    monkeypatch.setattr(speaking_transcricao.time, "sleep", lambda s: None)
    vistos = []
    speaking_transcricao.esperar_modelo(lambda e: vistos.append(e["percentual"]))
    assert vistos == [30, 80]


# --- Andamento na API ---

def test_andamento_aparece_enquanto_processa_e_some_depois(monkeypatch):
    monkeypatch.setattr(speaking_processamento, "_em_execucao", {7})
    monkeypatch.setattr(speaking_processamento, "_andamento", {})
    speaking_processamento._marcar(7, speaking_processamento.TRANSCREVENDO, atual=2, total=3)
    andamento = speaking_processamento.andamento(7)
    assert andamento["etapa"] == "transcrevendo"
    assert (andamento["atual"], andamento["total"]) == (2, 3)
    assert andamento["segundos_na_etapa"] >= 0

    speaking_processamento._em_execucao.discard(7)
    assert speaking_processamento.andamento(7) is None


def test_progresso_do_download_nao_reinicia_o_relogio_da_etapa(monkeypatch):
    monkeypatch.setattr(speaking_processamento, "_em_execucao", {8})
    monkeypatch.setattr(speaking_processamento, "_andamento", {})
    etapa = speaking_processamento.PREPARANDO_RECONHECIMENTO
    speaking_processamento._marcar(8, etapa, percentual=10)
    speaking_processamento._andamento[8]["desde"] -= 50
    speaking_processamento._marcar(8, etapa, percentual=60)
    andamento = speaking_processamento.andamento(8)
    assert andamento["percentual"] == 60
    assert andamento["segundos_na_etapa"] >= 50
