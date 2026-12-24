"""
Cliente da Sefin Nacional (Emissor Nacional da NFS-e) — API REST com mTLS.

Caminho dos optantes do Simples Nacional (ME/EPP), inclusive em municípios com emissor
próprio. Para os demais contribuintes de Macapá, use ComunicacaoNFSeNacional (ISSNet).

    dps = construir_dps_sefin(config, tomador)
    resultado = ComunicacaoSefinNacional("cert.pfx", "senha").emitir(dps)
    if resultado["sucesso"]:
        resultado["chave"], resultado["nfse_xml"]
"""

from __future__ import annotations

import base64
import gzip
import re
from typing import Any

import requests
from lxml import etree

from pynfe.entidades.certificado import CertificadoA1
from pynfe.entidades.dps import DPS
from pynfe.processamento.assinatura_nfse_nacional import AssinaturaNFSeNacional
from pynfe.processamento.serializacao_nfse_nacional import (
    resolver_id_dps,
    serializar_cancelar_nfse,
    serializar_dps,
)
from pynfe.utils.nfse.nacional import (
    AMBIENTE_HOMOLOGACAO,
    AMBIENTE_PRODUCAO,
    PADRAO_CHAVE_NFSE,
    VERSAO_DPS_SEFIN,
)

SEFIN_URLS = {
    AMBIENTE_PRODUCAO: {
        "sefin": "https://sefin.nfse.gov.br/v2",  # leiaute 1.02; /SefinNacional segue no 1.01
        "adn": "https://adn.nfse.gov.br",
    },
    # "Produção restrita" é o ambiente de homologação da NFS-e Nacional
    AMBIENTE_HOMOLOGACAO: {
        "sefin": "https://sefin.producaorestrita.nfse.gov.br/SefinNacional",
        "adn": "https://adn.producaorestrita.nfse.gov.br",
    },
}
EVENTO_CANCELAMENTO = 101101


def _compactar(xml: etree._Element) -> str:
    conteudo = etree.tostring(xml, encoding="utf-8", xml_declaration=True)
    return base64.b64encode(gzip.compress(conteudo)).decode("ascii")


def _descompactar(conteudo: str) -> str:
    dados = base64.b64decode(conteudo)
    if not dados.startswith(b"\x1f\x8b"):  # GET de eventos devolve base64 duplo
        dados = base64.b64decode(dados)
    return gzip.decompress(dados).decode("utf-8-sig")


def _validar_chave(chave: str) -> str:
    chave = str(chave or "").strip()
    if not PADRAO_CHAVE_NFSE.fullmatch(chave):
        raise ValueError("Chave de acesso da NFS-e inválida (50 posições).")
    return chave


def _mensagens(itens: Any) -> list[dict]:
    if isinstance(itens, dict):
        itens = [itens]
    saida = []
    for item in itens or []:
        campos = {str(k).lower(): v for k, v in item.items()}
        saida.append(
            {
                "codigo": campos.get("codigo"),
                "mensagem": campos.get("descricao") or campos.get("mensagem"),
                "complemento": campos.get("complemento"),
            }
        )
    return saida


class ComunicacaoSefinNacional:
    """
    Emissão, consulta e cancelamento na Sefin Nacional.

    Os métodos devolvem dict com: sucesso, status (HTTP), chave, id_dps, nfse_xml,
    evento_xml, erros, alertas e raw. Falhas de rede propagam a exceção de requests.

    Nenhum POST é repetido automaticamente. Se emitir() falhar por rede ou timeout,
    chame consultar_dps(id) antes de reenviar: a NFS-e pode ter sido gerada.
    """

    def __init__(self, certificado: str, senha: str, homologacao: bool = True):
        self.certificado = certificado
        self.senha = senha
        self.ambiente = AMBIENTE_HOMOLOGACAO if homologacao else AMBIENTE_PRODUCAO
        self._urls = SEFIN_URLS[self.ambiente]
        self._assinador = AssinaturaNFSeNacional(certificado, senha, manter_acentos=True)

    def emitir(self, dps: DPS) -> dict:
        """Envia a DPS e devolve a NFS-e gerada (processamento síncrono)."""
        if int(dps.ambiente or 0) != self.ambiente:
            raise ValueError(
                f"DPS com tpAmb={dps.ambiente} não pode ser enviada ao ambiente {self.ambiente}."
            )
        xml = self._assinador.assinar_dps(serializar_dps(dps))
        resp = self._requisitar(
            "POST", f"{self._urls['sefin']}/nfse", json={"dpsXmlGZipB64": _compactar(xml)}
        )
        resultado = self._interpretar(resp)
        # Não usa o idDps da resposta: a API 1.8 devolve nele o Id da NFS-e
        resultado["id_dps"] = resolver_id_dps(dps)
        return resultado

    def consultar(self, chave: str) -> dict:
        """NFS-e autorizada, pela chave de acesso."""
        url = f"{self._urls['sefin']}/nfse/{_validar_chave(chave)}"
        return self._interpretar(self._requisitar("GET", url))

    def consultar_dps(self, id_dps: str) -> dict:
        """Chave da NFS-e gerada a partir do Id da DPS (404 = nenhuma nota gerada)."""
        if not re.fullmatch(r"DPS\d{42}", str(id_dps or "")):
            raise ValueError("Id da DPS deve ser 'DPS' seguido de 42 dígitos.")
        # Sem o literal "DPS": a versão 1.8 da API o rejeita (E2400)
        url = f"{self._urls['sefin']}/dps/{id_dps[3:]}"
        return self._interpretar(self._requisitar("GET", url))

    def cancelar(self, chave: str, codigo_motivo: int, motivo: str) -> dict:
        """Cancela a NFS-e. Motivos: 1=erro na emissão, 2=serviço não prestado, 9=outros."""
        chave = _validar_chave(chave)
        xml = serializar_cancelar_nfse(
            chave, codigo_motivo, motivo, ambiente=self.ambiente, versao=VERSAO_DPS_SEFIN
        )
        assinado = self._assinador.assinar_cancelamento(xml)
        url = f"{self._urls['sefin']}/nfse/{chave}/eventos"
        return self._interpretar(
            self._requisitar(
                "POST", url, json={"pedidoRegistroEventoXmlGZipB64": _compactar(assinado)}
            )
        )

    def consultar_evento(
        self, chave: str, tipo: int = EVENTO_CANCELAMENTO, sequencia: int = 1
    ) -> dict:
        chave = _validar_chave(chave)
        url = f"{self._urls['sefin']}/nfse/{chave}/eventos/{int(tipo)}/{int(sequencia)}"
        return self._interpretar(self._requisitar("GET", url))

    def baixar_danfse(self, chave: str) -> bytes:
        """PDF oficial do DANFSe. Alternativa offline: danfse_nfse_nacional."""
        resp = self._requisitar("GET", f"{self._urls['adn']}/danfse/{_validar_chave(chave)}")
        resp.raise_for_status()
        if not resp.content.startswith(b"%PDF"):
            raise ValueError("Resposta do serviço de DANFSe não é um PDF.")
        return resp.content

    def consultar_convenio(self, ibge: str) -> dict | None:
        """Parâmetros do convênio do município, ou None se inativo neste ambiente."""
        url = f"{self._urls['adn']}/parametrizacao/{int(ibge):07d}/convenio"
        resp = self._requisitar("GET", url)
        if resp.status_code == 404:
            return None
        resp.raise_for_status()
        return resp.json().get("parametrosConvenio")

    def _requisitar(self, metodo: str, url: str, json: dict | None = None) -> requests.Response:
        cert_a1 = CertificadoA1(self.certificado)
        try:
            chave, cert = cert_a1.separar_arquivo(self.senha, caminho=True)
            return requests.request(metodo, url, json=json, cert=(cert, chave), timeout=60)
        finally:
            cert_a1.excluir()

    @staticmethod
    def _interpretar(resp: requests.Response) -> dict:
        try:
            corpo = resp.json()
        except ValueError:
            corpo = {}
        if not isinstance(corpo, dict):
            corpo = {}
        erros = _mensagens(corpo.get("erros") or corpo.get("erro"))
        if not resp.ok and not erros:
            erros = [
                {
                    "codigo": f"HTTP_{resp.status_code}",
                    "mensagem": (resp.text or "").strip()[:500] or f"HTTP {resp.status_code}",
                    "complemento": None,
                }
            ]
        nfse, evento = corpo.get("nfseXmlGZipB64"), corpo.get("eventoXmlGZipB64")
        if not evento and corpo.get("eventos"):
            evento = corpo["eventos"][0].get("arquivoXml")
        return {
            "sucesso": resp.ok and not erros,
            "status": resp.status_code,
            "chave": corpo.get("chaveAcesso"),
            "id_dps": corpo.get("idDps") or corpo.get("idDPS"),
            "nfse_xml": _descompactar(nfse) if nfse else None,
            "evento_xml": _descompactar(evento) if evento else None,
            "erros": erros,
            "alertas": _mensagens(corpo.get("alertas")),
            "raw": resp.text,
        }
