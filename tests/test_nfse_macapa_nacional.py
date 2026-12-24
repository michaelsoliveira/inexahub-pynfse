import unittest
from unittest import mock

from pynfe.entidades.dps import LoteDPS
from pynfe.processamento import comunicacao_nfse_issnet, comunicacao_nfse_nacional
from pynfe.processamento.comunicacao_nfse_issnet import ComunicacaoISSNetMunicipal
from pynfe.processamento.comunicacao_nfse_nacional import ComunicacaoNFSeNacional
from pynfe.processamento.serializacao_nfse_nacional import (
    _resolver_cod_nbs,
    resolver_c_ind_op,
    serializar_cancelar_nfse,
    serializar_consultar_nfse_por_dps,
    serializar_consultar_nfse_servico_prestado,
    serializar_consultar_url_nfse,
    serializar_lote_assincrono,
)
from pynfe.utils.nfse import nacional
from pynfe.utils.nfse.nacional import url_nfse_nacional

NS = "{http://www.sped.fazenda.gov.br/nfse}"
CHAVE = "1600303" + "1" + "2" + "12345678000195" + "0" * 27


class UrlNacionalTest(unittest.TestCase):
    def test_producao_macapa_inclui_municipio(self):
        self.assertIn("/wsnfsenacional/macapa/nfse.asmx", url_nfse_nacional(False, "1600303"))

    def test_homologacao_unica(self):
        self.assertIn("/wsnfsenacional/homologacao/nfse.asmx", url_nfse_nacional(True))

    def test_producao_sem_municipio_falha(self):
        with self.assertRaises(ValueError):
            url_nfse_nacional(False)

    def test_metodos_conforme_wsdl(self):
        self.assertEqual(nacional.METODO_CONSULTAR_NFSE_DPS, "ConsultarNfseDps")
        self.assertEqual(nacional.METODO_CONSULTAR_NFSE_FAIXA, "ConsultarNfsePorFaixa")


class TransporteTest(unittest.TestCase):
    def test_uma_unica_tentativa_com_tls_verificado(self):
        for modulo, classe in (
            (comunicacao_nfse_nacional, ComunicacaoNFSeNacional),
            (comunicacao_nfse_issnet, ComunicacaoISSNetMunicipal),
        ):
            with (
                self.subTest(classe=classe.__name__),
                mock.patch.object(
                    modulo.requests, "post", side_effect=modulo.requests.exceptions.ReadTimeout
                ) as post,
            ):
                with self.assertRaises(modulo.requests.exceptions.ReadTimeout):
                    classe._http_post("https://x", b"", {}, ("c", "k"))
                self.assertEqual(post.call_count, 1)
                self.assertNotEqual(post.call_args.kwargs.get("verify"), False)


class MensagensTest(unittest.TestCase):
    def _tags(self, el):
        return [filho.tag.replace(NS, "") for filho in el]

    def test_consulta_por_dps(self):
        xml = serializar_consultar_nfse_por_dps("12345678000195", "1", "70002", "3")
        self.assertEqual(self._tags(xml), ["IdentificacaoDps", "Prestador"])
        self.assertEqual(self._tags(xml[0]), ["NumDPS", "SerieDPS"])

    def test_consultas_por_periodo(self):
        for fn in (serializar_consultar_nfse_servico_prestado, serializar_consultar_url_nfse):
            xml = fn("12345678000195", "1", data_inicial="2026-12-01", data_final="2026-12-31")
            self.assertEqual(self._tags(xml), ["Prestador", "PeriodoEmissao", "Pagina"])
            with self.assertRaises(ValueError):
                fn("12345678000195", "1", data_inicial="2026-12-01")

    def test_lote_assincrono(self):
        lote = LoteDPS(numero_lote="1", prestador_cnpj="12345678000195")
        self.assertEqual(serializar_lote_assincrono(lote, []).tag, NS + "EnviarLoteDpsEnvio")

    def test_cancelamento(self):
        inf = serializar_cancelar_nfse(CHAVE, 1, "Erro na emissao da nota")[0]
        self.assertEqual(inf.get("Id"), f"PRE{CHAVE}101101")
        self.assertEqual(inf.findtext(NS + "CNPJAutor"), "12345678000195")

    def test_cancelamento_rejeita_id_dps(self):
        with self.assertRaises(ValueError):
            serializar_cancelar_nfse("DPS" + "1" * 42, 1, "x")


class ServicoProgramacaoTest(unittest.TestCase):
    def test_codigos_programacao(self):
        self.assertEqual(_resolver_cod_nbs("010201"), "115022000")
        self.assertEqual(resolver_c_ind_op("010201"), "100301")

    def test_servico_sem_padrao_nao_herda_nbs_de_saude(self):
        self.assertIsNone(_resolver_cod_nbs("170101"))


class AbrasfHomologacaoTest(unittest.TestCase):
    URL = "https://nfse.issnetonline.com.br/abrasf204/macapa/nfse.asmx"

    def test_bloqueia_emissao_em_endpoint_de_producao(self):
        comm = ComunicacaoISSNetMunicipal.__new__(ComunicacaoISSNetMunicipal)
        comm.url = self.URL
        comm.homologacao = True
        for chamada in (
            lambda: comm.enviar_lote_sincrono([{}]),
            lambda: comm.recepcionar_lote([{}]),
            lambda: comm.gerar_nfse({}),
            lambda: comm.cancelar_nfse("1", "1600303", "1", "1"),
        ):
            with self.assertRaisesRegex(ValueError, "Homologação indisponível"):
                chamada()


if __name__ == "__main__":
    unittest.main()
