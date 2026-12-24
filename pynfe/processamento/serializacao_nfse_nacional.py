# Serialização XML para NFS-e Padrão Nacional v1.01
# Manual NotaControl/ISS.net — usa lxml diretamente (sem PyXB)

from __future__ import annotations

import datetime
from decimal import Decimal
from typing import Any, Optional

import lxml.etree as etree

from pynfe.entidades.dps import DPS, LoteDPS
from pynfe.utils.nfse.nacional import (
    ISSNET_HOMOLOGACAO_CLOC_EMI,
    NAMESPACE_NFSE_NACIONAL,
    PADRAO_CHAVE_NFSE,
    VERSAO_DPS_SEFIN,
    VERSAO_NFSE_NACIONAL,
)
from pynfe.utils.nfse.nacional.id_dps import (
    IdDpsModo,
    format_n_dps_id_nacional,
    format_n_dps_portal,
    format_serie_elemento_portal,
    format_serie_portal,
    gerar_id_dps,
    tp_inscr_from_prestador,
)

NS = NAMESPACE_NFSE_NACIONAL

# NBS padrão por código de tributação nacional
_NBS_POR_TRIB_NAC = {
    "010201": "115022000",  # Programação — software sob encomenda (1.1502.20.00)
    "040101": "123012200",
    "040201": "123012200",
    "040301": "123012200",
}


def _tag(pai: etree._Element, local: str, texto: Any | None = None) -> etree._Element:
    el = etree.SubElement(pai, "{%s}%s" % (NS, local))
    if texto is not None:
        el.text = str(texto)
    return el


def _formatar_decimal(valor) -> Optional[str]:
    if valor is None:
        return None
    return "{:.2f}".format(valor)


def _c_trib_mun_from_nacional(cod_nacional: str) -> Optional[str]:
    """
    Deriva cTribMun (3 díg.) a partir de cTribNac (6 díg.).
    Ex.: 040101 → item 04, subitem 01 → serviço 4.01 → 401.
    """
    nac = "".join(c for c in str(cod_nacional or "") if c.isdigit())
    if len(nac) < 4:
        return None
    item = int(nac[0:2])
    subitem = nac[2:4]
    derived = f"{item}{subitem}"
    if len(derived) <= 3:
        return derived.zfill(3)
    return derived[-3:]


def _normalizar_cod_trib_municipal(
    cod_nacional: str, cod_municipal: str | None = None
) -> Optional[str]:
    """TCCodTribMun — exatamente 3 dígitos numéricos."""
    digits = "".join(c for c in str(cod_municipal or "") if c.isdigit())
    if 1 <= len(digits) <= 3:
        # Código do cadastro municipal do contribuinte (ConsultarDadosCadastrais);
        # não segue necessariamente a numeração da LC 116 (ex.: "4" → "004").
        return digits.zfill(3)
    if len(digits) == 6:
        return _c_trib_mun_from_nacional(digits)
    if len(digits) > 3:
        return digits[-3:]
    return _c_trib_mun_from_nacional(cod_nacional)


def _format_c_trib_mun(cod_nacional: str, cod_municipal: str | None = None) -> str:
    """cTribMun layout ISS.net validado: 6 dígitos (mesmo formato de cTribNac)."""
    mun_digits = "".join(c for c in str(cod_municipal or "") if c.isdigit())
    if len(mun_digits) == 6:
        return mun_digits.zfill(6)[-6:]
    nac = "".join(c for c in str(cod_nacional or "") if c.isdigit()).zfill(6)[-6:]
    return nac


def _format_c_trib_mun_issnet(cod_nacional: str, cod_municipal: str, cod_ibge: str) -> str:
    """Layout legado ISSNet: IBGE(7) + código municipal (3)."""
    ibge = "".join(c for c in str(cod_ibge or "") if c.isdigit()).zfill(7)[:7]
    mun = _normalizar_cod_trib_municipal(cod_nacional, cod_municipal) or "401"
    return f"{ibge}{mun}"


def _resolver_cod_nbs(cod_trib_nac: str, cod_nbs: str | None = None) -> str | None:
    if cod_nbs:
        return "".join(c for c in str(cod_nbs) if c.isdigit())[:9]
    nac = "".join(c for c in str(cod_trib_nac or "") if c.isdigit()).zfill(6)[-6:]
    return _NBS_POR_TRIB_NAC.get(nac)


# Indicador de operação IBS/CBS (cIndOp) por código de tributação nacional
_IND_OP_POR_TRIB_NAC: dict[str, str] = {}
_IND_OP_PADRAO = "100301"  # demais serviços onerosos; "010101" → E0901 (inexistente)


def resolver_c_ind_op(cod_trib_nac: str | None, c_ind_op: str | None = None) -> str:
    if c_ind_op:
        return str(c_ind_op)
    nac = "".join(c for c in str(cod_trib_nac or "") if c.isdigit()).zfill(6)[-6:]
    return _IND_OP_POR_TRIB_NAC.get(nac, _IND_OP_PADRAO)


def _format_n_dps(numero) -> str:
    return format_n_dps_id_nacional(numero)


def _format_n_dps_elemento(numero) -> str:
    return format_n_dps_portal(numero)


def _format_serie_id(serie) -> str:
    return format_serie_portal(serie)


def _format_serie_elemento(serie) -> str:
    return format_serie_elemento_portal(serie)


def _format_numero_lote(numero: str) -> str:
    digits = "".join(c for c in str(numero) if c.isdigit())
    n = int(digits) if digits else 1
    return str(n).zfill(15)


def _id_lote(numero: str) -> str:
    digits = "".join(c for c in str(numero) if c.isdigit())
    n = int(digits) if digits else 1
    return f"Lote{n}"


def resolve_cod_municipio_emissao(cod_ibge: str, homologacao: bool, portal: bool = False) -> str:
    """
    Código IBGE do município emissor (cLocEmi / Id da DPS).

    portal=True (Macapá/ISSNet): IBGE real nos dois ambientes — com Campo Grande a
    homologação rejeita o contribuinte de Macapá (EM074/EM076).
    portal=False: homolog usa Campo Grande; produção usa IBGE informado.
    """
    cod = "".join(c for c in str(cod_ibge or "") if c.isdigit()).zfill(7)[:7]
    if homologacao and not (portal and cod.strip("0")):
        return ISSNET_HOMOLOGACAO_CLOC_EMI
    return cod or ISSNET_HOMOLOGACAO_CLOC_EMI


def _doc_prestador(prest) -> tuple[str, str]:
    if getattr(prest, "cnpj", None):
        return "2", "".join(c for c in prest.cnpj if c.isdigit()).zfill(14)[-14:]
    cpf = "".join(c for c in (prest.cpf or "") if c.isdigit()).zfill(11)[-11:]
    return "1", cpf


def _dh_emi_str(dps: DPS) -> str:
    dh = dps.data_hora_emissao or datetime.datetime.now()
    if hasattr(dh, "strftime"):
        if dh.tzinfo is None:
            return dh.strftime("%Y-%m-%dT%H:%M:%S") + "-03:00"
        return dh.isoformat(timespec="seconds")
    return str(dh)


def _data_competencia_str(dps: DPS) -> str:
    dc = dps.data_competencia
    if dc is None:
        return datetime.datetime.now().strftime("%Y-%m-%d")
    if hasattr(dc, "strftime"):
        return dc.strftime("%Y-%m-%d")
    return str(dc)


def _serializar_prestador(pai, prest) -> None:
    prest_el = _tag(pai, "prest")
    if prest.cnpj:
        _tag(prest_el, "CNPJ", "".join(c for c in prest.cnpj if c.isdigit()).zfill(14)[-14:])
    elif prest.cpf:
        _tag(prest_el, "CPF", "".join(c for c in prest.cpf if c.isdigit()).zfill(11)[-11:])
    if prest.inscricao_municipal:
        _tag(prest_el, "IM", prest.inscricao_municipal)
    reg = _tag(prest_el, "regTrib")
    _tag(reg, "opSimpNac", prest.opcao_simples_nacional or 1)
    if prest.regime_apuracao_simples is not None and int(prest.opcao_simples_nacional or 1) == 3:
        _tag(reg, "regApTribSN", prest.regime_apuracao_simples)
    _tag(reg, "regEspTrib", prest.regime_especial_tributacao or 0)


def _serializar_tomador(pai, toma) -> None:
    toma_el = _tag(pai, "toma")
    if toma.cnpj:
        _tag(toma_el, "CNPJ", "".join(c for c in toma.cnpj if c.isdigit()).zfill(14)[-14:])
    elif toma.cpf:
        _tag(toma_el, "CPF", "".join(c for c in toma.cpf if c.isdigit()).zfill(11)[-11:])
    if toma.razao_social:
        _tag(toma_el, "xNome", toma.razao_social[:150])
    if toma.cod_municipio or toma.cep or toma.logradouro:
        end_el = _tag(toma_el, "end")
        if toma.cod_municipio or toma.cep:
            end_nac = _tag(end_el, "endNac")
            if toma.cod_municipio:
                _tag(end_nac, "cMun", "".join(c for c in toma.cod_municipio if c.isdigit()).zfill(7)[:7])
            if toma.cep:
                _tag(end_nac, "CEP", "".join(c for c in toma.cep if c.isdigit())[:8])
        if toma.logradouro:
            _tag(end_el, "xLgr", toma.logradouro[:255])
        if toma.numero:
            _tag(end_el, "nro", toma.numero[:60])
        if toma.complemento:
            _tag(end_el, "xCpl", toma.complemento[:156])
        if toma.bairro:
            _tag(end_el, "xBairro", toma.bairro[:60])
    if toma.telefone:
        _tag(toma_el, "fone", toma.telefone[:15])
    if toma.email:
        _tag(toma_el, "email", toma.email[:80])


def _serializar_servico(pai, serv, dps: DPS) -> None:
    serv_el = _tag(pai, "serv")
    if serv.local_prestacao and serv.local_prestacao.cod_municipio:
        loc = _tag(serv_el, "locPrest")
        _tag(loc, "cLocPrestacao", serv.local_prestacao.cod_municipio)
    cod = serv.codigo
    if cod:
        c_serv = _tag(serv_el, "cServ")
        trib_nac = "".join(c for c in (cod.cod_tributacao_nacional or "") if c.isdigit()).zfill(6)[-6:]
        _tag(c_serv, "cTribNac", trib_nac)
        trib_mun = None
        if dps.layout != "sefin" or cod.cod_tributacao_municipal:
            trib_mun = _normalizar_cod_trib_municipal(trib_nac, cod.cod_tributacao_municipal)
        if trib_mun:
            _tag(c_serv, "cTribMun", trib_mun)
        # Leiaute 1.02 (Sefin): xDescServ é o último elemento de cServ
        if cod.descricao_servico and dps.layout != "sefin":
            _tag(c_serv, "xDescServ", cod.descricao_servico[:2000])
        nbs = _resolver_cod_nbs(trib_nac, cod.cod_nbs)
        if nbs:
            _tag(c_serv, "cNBS", nbs)
        if cod.cod_interno_contribuinte:
            _tag(c_serv, "cIntContrib", str(cod.cod_interno_contribuinte)[:20])
        if cod.descricao_servico and dps.layout == "sefin":
            _tag(c_serv, "xDescServ", cod.descricao_servico[:2000])


def _serializar_tributacao(val_el, tributacao) -> None:
    trib_el = _tag(val_el, "trib")
    trib_mun = tributacao.trib_municipal
    if trib_mun:
        tm = _tag(trib_el, "tribMun")
        _tag(tm, "tribISSQN", trib_mun.tributacao_issqn or 1)
        _tag(tm, "tpRetISSQN", trib_mun.tipo_retencao_issqn or 1)
        if trib_mun.aliquota is not None:
            _tag(tm, "pAliq", _formatar_decimal(trib_mun.aliquota))
    tot = _tag(trib_el, "totTrib")
    percentuais = (tributacao.p_tot_trib_fed, tributacao.p_tot_trib_est, tributacao.p_tot_trib_mun)
    if any(p is not None for p in percentuais):
        # Obrigatório para não optante do Simples: indTotTrib/pTotTribSN → E0713
        p_tot = _tag(tot, "pTotTrib")
        for tag, valor in zip(("pTotTribFed", "pTotTribEst", "pTotTribMun"), percentuais):
            _tag(p_tot, tag, _formatar_decimal(valor or 0))
    elif tributacao.p_tot_trib_sn is not None:
        _tag(tot, "pTotTribSN", _formatar_decimal(tributacao.p_tot_trib_sn))
    elif tributacao.ind_tot_trib is not None:
        _tag(tot, "indTotTrib", tributacao.ind_tot_trib)
    else:
        _tag(tot, "indTotTrib", 0)


def _serializar_valores(pai, valores) -> etree._Element:
    val_el = _tag(pai, "valores")
    vsp = _tag(val_el, "vServPrest")
    _tag(vsp, "vServ", _formatar_decimal(valores.valor_servico))
    if valores.tributacao:
        _serializar_tributacao(val_el, valores.tributacao)
    return val_el


def _serializar_ibscbs(pai, dps: DPS) -> None:
    """Grupo IBSCBS — obrigatório no schema ISS.net v1.01."""
    ibscbs_el = _tag(pai, "IBSCBS")
    sefin = dps.layout == "sefin"  # no 1.02, finNFSe/indDest/dest ficam em infDPS
    if not sefin:
        _tag(ibscbs_el, "finNFSe", 0)
    _tag(ibscbs_el, "indFinal", 1)
    _tag(ibscbs_el, "cIndOp", getattr(dps, "ibscbs_c_ind_op", None) or _IND_OP_PADRAO)
    if not sefin:
        _tag(ibscbs_el, "indDest", 0)

    toma = dps.tomador
    modo = getattr(dps, "ibscbs_modo", "minimo") or "minimo"
    if not sefin and dps.incluir_ibscbs and modo == "completo" and toma and int(dps.ambiente or 2) == 1:
        dest_el = _tag(ibscbs_el, "dest")
        doc_digits = "".join(
            c for c in str(getattr(toma, "cnpj", "") or getattr(toma, "cpf", "") or "") if c.isdigit()
        )
        if len(doc_digits) >= 14:
            _tag(dest_el, "CNPJ", doc_digits.zfill(14)[-14:])
        elif len(doc_digits) >= 11:
            _tag(dest_el, "CPF", doc_digits.zfill(11)[-11:])
        if toma.razao_social:
            _tag(dest_el, "xNome", toma.razao_social[:150])

    valores_el = _tag(ibscbs_el, "valores")
    trib_el = _tag(valores_el, "trib")
    gib = trib_el if sefin else _tag(trib_el, "gIBSCBS")  # 1.02 eliminou o nível gIBSCBS
    _tag(gib, "CST", "000")
    _tag(gib, "cClassTrib", "000001")


def resolver_id_dps(dps: DPS) -> str:
    """Retorna o atributo Id (TSIdDPS, 45 chars) para uma entidade DPS."""
    prest = dps.prestador
    tp_inscr, inscr = _doc_prestador(prest)
    raw_modo = getattr(dps, "id_dps_modo", "issnet_portal") or "issnet_portal"
    id_modo: IdDpsModo = "nacional_padrao" if raw_modo == "nacional_padrao" else "issnet_portal"
    return gerar_id_dps(
        dps.cod_municipio_emissao,
        tp_inscr,
        inscr,
        dps.serie,
        dps.numero_dps,
        modo=id_modo,
    )


def serializar_dps(dps: DPS) -> etree._Element:
    """Serializa uma DPS (sem assinatura) para NFS-e Nacional v1.01."""
    raiz = etree.Element(
        "{%s}DPS" % NS,
        nsmap={None: NS},
        versao=VERSAO_DPS_SEFIN if dps.layout == "sefin" else VERSAO_NFSE_NACIONAL,
    )
    prest = dps.prestador
    id_dps = resolver_id_dps(dps)
    inf = etree.SubElement(raiz, "{%s}infDPS" % NS, Id=id_dps)
    _tag(inf, "tpAmb", dps.ambiente or 2)
    _tag(inf, "dhEmi", _dh_emi_str(dps))
    if dps.versao_aplicativo:
        _tag(inf, "verAplic", dps.versao_aplicativo[:20])
    _tag(inf, "serie", _format_serie_elemento(dps.serie))
    _tag(inf, "nDPS", _format_n_dps_elemento(dps.numero_dps))
    _tag(inf, "dCompet", _data_competencia_str(dps))
    _tag(inf, "tpEmit", dps.tipo_emitente or 1)
    if dps.layout == "sefin":
        _tag(inf, "finNFSe", 0)
    _tag(inf, "cLocEmi", dps.cod_municipio_emissao)

    if prest:
        _serializar_prestador(inf, prest)
    if dps.tomador:
        _serializar_tomador(inf, dps.tomador)
    if dps.layout == "sefin":
        _tag(inf, "indDest", 0)
    if dps.servico:
        _serializar_servico(inf, dps.servico, dps)
    if dps.valores:
        _serializar_valores(inf, dps.valores)
    if dps.layout != "sefin" or dps.incluir_ibscbs:
        _serializar_ibscbs(inf, dps)
    return raiz


def _prestador_lote_element(lote: LoteDPS) -> etree._Element:
    prest = etree.Element("{%s}Prestador" % NS)
    if lote.prestador_cpf:
        _tag(prest, "CPF", "".join(c for c in lote.prestador_cpf if c.isdigit()).zfill(11)[-11:])
    else:
        _tag(prest, "CNPJ", "".join(c for c in lote.prestador_cnpj if c.isdigit()).zfill(14)[-14:])
    if lote.prestador_inscricao_municipal:
        _tag(prest, "IM", lote.prestador_inscricao_municipal)
    return prest


def _montar_lote_xml(lote: LoteDPS, dps_assinadas: list, tag_raiz: str) -> etree._Element:
    raiz = etree.Element("{%s}%s" % (NS, tag_raiz), nsmap={None: NS})
    num_fmt = _format_numero_lote(lote.numero_lote)
    lote_el = etree.SubElement(
        raiz,
        "{%s}LoteDps" % NS,
        Id=_id_lote(lote.numero_lote),
        versao=VERSAO_NFSE_NACIONAL,
    )
    _tag(lote_el, "NumeroLote", num_fmt)
    lote_el.append(_prestador_lote_element(lote))
    _tag(lote_el, "QuantidadeDps", len(dps_assinadas))
    if dps_assinadas:
        lista = _tag(lote_el, "ListaDps")
        for dps_xml in dps_assinadas:
            lista.append(dps_xml)
    return raiz


def serializar_lote_sincrono(lote: LoteDPS, dps_assinadas: list) -> etree._Element:
    return _montar_lote_xml(lote, dps_assinadas, "EnviarLoteDpsSincronoEnvio")


def serializar_lote_assincrono(lote: LoteDPS, dps_assinadas: list) -> etree._Element:
    return _montar_lote_xml(lote, dps_assinadas, "EnviarLoteDpsEnvio")


def _prestador_consulta(pai, doc: str, im: str, usar_cpf: bool = False) -> None:
    prest = _tag(pai, "Prestador")
    digits = "".join(c for c in doc if c.isdigit())
    if usar_cpf or len(digits) == 11:
        _tag(prest, "CPF", digits.zfill(11)[-11:])
    else:
        _tag(prest, "CNPJ", digits.zfill(14)[-14:])
    if im:
        _tag(prest, "IM", im)


def _periodo_emissao(pai, data_inicial: str | None, data_final: str | None) -> None:
    """PeriodoEmissao — alternativa (choice) a NumeroNfse nas consultas."""
    if not (data_inicial and data_final):
        raise ValueError("Informe numero_nfse ou data_inicial e data_final.")
    periodo = _tag(pai, "PeriodoEmissao")
    _tag(periodo, "DataInicial", data_inicial)
    _tag(periodo, "DataFinal", data_final)


def serializar_cancelar_nfse(
    chave_nfse: str,
    codigo_motivo: int,
    motivo: str,
    versao_aplicativo: str = "pynfse-1.0.0",
    ambiente: int = 2,
    versao: str = VERSAO_NFSE_NACIONAL,
) -> etree._Element:
    """
    Pedido de cancelamento (evento e101101).

    chave_nfse: 50 posições — cMun(7) + ambGer(1) + tpInsc(1) + inscrição(14) + ...
    O autor do evento (prestador) é obtido da própria chave.
    """
    chave = str(chave_nfse or "").strip().upper()
    chave = chave[3:] if chave.startswith("NFS") else chave
    if not PADRAO_CHAVE_NFSE.fullmatch(chave):
        raise ValueError(
            "Cancelamento exige a chave de acesso da NFS-e (50 posições), não o Id da DPS."
        )
    ped = etree.Element("{%s}pedRegEvento" % NS, nsmap={None: NS}, versao=versao)
    inf = etree.SubElement(ped, "{%s}infPedReg" % NS, Id=f"PRE{chave}101101")
    _tag(inf, "tpAmb", ambiente)
    _tag(inf, "verAplic", versao_aplicativo[:20])
    _tag(inf, "dhEvento", datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S") + "-03:00")
    inscricao = chave[9:23]
    if chave[8] == "1":
        _tag(inf, "CPFAutor", inscricao[-11:])
    else:
        _tag(inf, "CNPJAutor", inscricao)
    _tag(inf, "chNFSe", chave)
    det = _tag(inf, "e101101")
    _tag(det, "xDesc", "Cancelamento de NFS-e")
    _tag(det, "cMotivo", codigo_motivo)
    _tag(det, "xMotivo", (motivo or "")[:255])
    return ped


def serializar_consultar_lote(
    prestador_doc: str,
    prestador_im: str,
    protocolo: str,
    usar_cpf: bool = False,
) -> etree._Element:
    raiz = etree.Element("{%s}ConsultarLoteDpsEnvio" % NS, nsmap={None: NS})
    _prestador_consulta(raiz, prestador_doc, prestador_im, usar_cpf=usar_cpf)
    _tag(raiz, "Protocolo", protocolo)
    return raiz


def serializar_consultar_nfse_por_dps(
    prestador_doc: str,
    prestador_im: str,
    serie: str,
    numero_dps: str,
    usar_cpf: bool = False,
) -> etree._Element:
    raiz = etree.Element("{%s}ConsultarNfseDpsEnvio" % NS, nsmap={None: NS})
    ident = _tag(raiz, "IdentificacaoDps")
    # Ordem do XSD do webservice (o manual lista SerieDPS primeiro)
    _tag(ident, "NumDPS", _format_n_dps_elemento(numero_dps))
    _tag(ident, "SerieDPS", _format_serie_elemento(serie))
    _prestador_consulta(raiz, prestador_doc, prestador_im, usar_cpf=usar_cpf)
    return raiz


def serializar_consultar_nfse_servico_prestado(
    prestador_doc: str,
    prestador_im: str,
    numero_nfse: str | None = None,
    data_inicial: str | None = None,
    data_final: str | None = None,
    pagina: int = 1,
    usar_cpf: bool = False,
) -> etree._Element:
    raiz = etree.Element("{%s}ConsultarNfseServicoPrestadoEnvio" % NS, nsmap={None: NS})
    _prestador_consulta(raiz, prestador_doc, prestador_im, usar_cpf=usar_cpf)
    if numero_nfse:
        _tag(raiz, "NumeroNfse", numero_nfse)
    else:
        _periodo_emissao(raiz, data_inicial, data_final)
    _tag(raiz, "Pagina", pagina)
    return raiz


def serializar_consultar_dados_cadastrais(prestador_cnpj: str, prestador_im: str) -> etree._Element:
    raiz = etree.Element("{%s}ConsultarDadosCadastraisEnvio" % NS, nsmap={None: NS})
    _prestador_consulta(raiz, prestador_cnpj, prestador_im, usar_cpf=False)
    return raiz


def serializar_consultar_dps_disponivel(
    prestador_doc: str,
    prestador_im: str,
    pagina: int = 1,
    usar_cpf: bool = False,
) -> etree._Element:
    raiz = etree.Element("{%s}ConsultarDpsDisponivelEnvio" % NS, nsmap={None: NS})
    _prestador_consulta(raiz, prestador_doc, prestador_im, usar_cpf=usar_cpf)
    _tag(raiz, "Pagina", pagina)
    return raiz


def serializar_consultar_url_nfse(
    prestador_doc: str,
    prestador_im: str,
    numero_nfse: str | None = None,
    data_inicial: str | None = None,
    data_final: str | None = None,
    pagina: int = 1,
    usar_cpf: bool = False,
) -> etree._Element:
    raiz = etree.Element("{%s}ConsultarUrlNfseEnvio" % NS, nsmap={None: NS})
    _prestador_consulta(raiz, prestador_doc, prestador_im, usar_cpf=usar_cpf)
    if numero_nfse:
        _tag(raiz, "NumeroNfse", numero_nfse)
    else:
        _periodo_emissao(raiz, data_inicial, data_final)
    _tag(raiz, "Pagina", pagina)
    return raiz
