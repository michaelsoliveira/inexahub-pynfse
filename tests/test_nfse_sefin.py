import base64
import datetime
import gzip
import json
import pathlib
import unittest
from decimal import Decimal
from unittest import mock

import requests
from lxml import etree

from pynfe.processamento import comunicacao_nfse_sefin as mod
from pynfe.processamento.assinatura_nfse_nacional import normalizar_texto_nacional
from pynfe.processamento.serializacao_nfse_nacional import serializar_cancelar_nfse, serializar_dps
from pynfe.utils.nfse.nacional import construir_dps_sefin

NS = "{http://www.sped.fazenda.gov.br/nfse}"
CHAVE = "1600303" + "2" + "2" + "12345678000195" + "0" * 27
CONFIG = {
    "ibge": "1600303",
    "homologacao": True,
    "ambiente": 2,
    "serie": "900",
    "numero_dps": "1",
    "cnpj": "12345678000195",
    "opcao_simples_nacional": 3,
    "cod_tributacao_nacional": "010201",
    "descricao_servico": "Programacao",
    "valor_servicos": "10.00",
    "aliquota_iss_percentual": Decimal(5),
    "p_tot_trib_sn": Decimal(0),
}


def _resp(status, corpo):
    r = requests.Response()
    r.status_code = status
    r._content = corpo if isinstance(corpo, bytes) else json.dumps(corpo).encode()
    return r


def _cliente(homologacao=True):
    with mock.patch.object(mod, "AssinaturaNFSeNacional"):
        c = mod.ComunicacaoSefinNacional("c.pfx", "s", homologacao=homologacao)
    c._assinador.assinar_dps.side_effect = lambda x: x
    c._assinador.assinar_cancelamento.side_effect = lambda x: x
    return c


class DpsSefinTest(unittest.TestCase):
    def test_simples_me_epp(self):
        xml = serializar_dps(construir_dps_sefin(CONFIG))
        for tag in ("IM", "cTribMun", "IBSCBS", "pAliq"):
            self.assertIsNone(xml.find(f".//{NS}{tag}"), tag)
        self.assertEqual(xml.findtext(f".//{NS}opSimpNac"), "3")
        self.assertEqual(xml.findtext(f".//{NS}regApTribSN"), "1")
        self.assertEqual(xml.findtext(f".//{NS}cLocEmi"), "1600303")
        self.assertEqual(xml.findtext(f".//{NS}pTotTribSN"), "0.00")

    def test_emissao_com_margem_de_relogio(self):
        dps = construir_dps_sefin(CONFIG)
        agora = datetime.datetime.now(dps.data_hora_emissao.tzinfo)
        self.assertGreaterEqual((agora - dps.data_hora_emissao).total_seconds(), 59)
        self.assertLessEqual(dps.data_competencia, dps.data_hora_emissao.date())

    def test_acentos_e_referencia_interna(self):
        config = {**CONFIG, "cod_interno_contribuinte": "abc123"}
        config["descricao_servico"] = "Serviço de programação – “teste”"
        xml = serializar_dps(construir_dps_sefin(config))
        self._validar("DPS_v1.02.xsd", xml)  # inclui a posição de cIntContrib
        texto = normalizar_texto_nacional(etree.tostring(xml, encoding="unicode"))
        serv = etree.fromstring(texto).findtext(".//{*}xDescServ")
        self.assertEqual(serv, 'Serviço de programação - "teste"')
        self.assertEqual(normalizar_texto_nacional("ac\u0327a\u0303o\u200b"), "ação")

    def _validar(self, arquivo, xml):
        pasta = pathlib.Path(mod.__file__).parents[1] / "data/XSDs/NFS-e/Nacional/1.02"
        esquema = etree.XMLSchema(etree.parse(str(pasta / arquivo)))
        esquema.assertValid(etree.fromstring(etree.tostring(xml)))

    def test_xsd_oficial(self):
        tomador = {
            "tomador_nome": "Cliente",
            "tomador_doc": "52998224725",
            "tomador_cod_municipio": "1600303",
            "tomador_cep": "68903359",
            "tomador_logradouro": "Rua",
            "tomador_numero": "1",
            "tomador_bairro": "Centro",
        }
        for extra in ({}, {"incluir_ibscbs": True}, {"opcao_simples_nacional": 1}):
            with self.subTest(extra):
                dps = construir_dps_sefin({**CONFIG, **extra}, tomador)
                self._validar("DPS_v1.02.xsd", serializar_dps(dps))
        evento = serializar_cancelar_nfse(CHAVE, 1, "Erro na emissao da nota", versao="1.02")
        self._validar("pedRegEvento_v1.02.xsd", evento)


class ClienteSefinTest(unittest.TestCase):
    def test_emitir(self):
        nfse = base64.b64encode(gzip.compress(b"<NFSe/>")).decode()
        corpo = {"chaveAcesso": CHAVE, "idDps": "NFS" + CHAVE, "nfseXmlGZipB64": nfse}
        c = _cliente()
        with mock.patch.object(c, "_requisitar", return_value=_resp(201, corpo)) as req:
            r = c.emitir(construir_dps_sefin(CONFIG))
        self.assertTrue(r["sucesso"])
        self.assertEqual((r["chave"], r["nfse_xml"]), (CHAVE, "<NFSe/>"))
        self.assertEqual(r["id_dps"], "DPS1600303212345678000195" + "00900" + "1".zfill(15))
        self.assertIn("producaorestrita", req.call_args.args[1])
        enviado = gzip.decompress(base64.b64decode(req.call_args.kwargs["json"]["dpsXmlGZipB64"]))
        self.assertIn(b"<infDPS", enviado)

    def test_nao_mistura_ambientes(self):
        c = _cliente(homologacao=False)
        with mock.patch.object(c, "_requisitar") as req, self.assertRaises(ValueError):
            c.emitir(construir_dps_sefin(CONFIG))
        req.assert_not_called()

    def test_erros(self):
        for corpo in (
            {"erros": [{"Codigo": "E1", "Descricao": "x"}]},
            {"erro": {"codigo": "E1", "descricao": "x"}},
        ):
            r = mod.ComunicacaoSefinNacional._interpretar(_resp(400, corpo))
            self.assertFalse(r["sucesso"])
            self.assertEqual(r["erros"][0]["codigo"], "E1")
        r = mod.ComunicacaoSefinNacional._interpretar(_resp(503, b"<html>"))
        self.assertEqual(r["erros"][0]["codigo"], "HTTP_503")

    def test_cancelar_usa_ambiente_do_cliente(self):
        c = _cliente(homologacao=False)
        with mock.patch.object(c, "_requisitar", return_value=_resp(201, {})) as req:
            c.cancelar(CHAVE, 1, "Erro na emissao da nota")
        xml = gzip.decompress(
            base64.b64decode(req.call_args.kwargs["json"]["pedidoRegistroEventoXmlGZipB64"])
        )
        self.assertIn(b"<tpAmb>1</tpAmb>", xml)

    def test_consulta_evento_base64_duplo(self):
        b64 = base64.b64encode(base64.b64encode(gzip.compress(b"<evento/>"))).decode()
        r = mod.ComunicacaoSefinNacional._interpretar(
            _resp(200, {"eventos": [{"tipoEvento": 101101, "arquivoXml": b64}]})
        )
        self.assertEqual(r["evento_xml"], "<evento/>")

    def test_valida_identificadores(self):
        c = _cliente()
        for chamada in (lambda: c.consultar("123"), lambda: c.consultar_dps("DPS1")):
            with self.assertRaises(ValueError):
                chamada()


if __name__ == "__main__":
    unittest.main()
