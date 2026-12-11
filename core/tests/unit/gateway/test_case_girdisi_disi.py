"""Case girdisi dışı demo bayileri (`cases.testdata.CASE_GIRDISI_DISI`: bayi3, apbayi).

bayi3 doğrulama ajanının, apbayi Agent Probe'un bayi asistanı servis ucunun sabit bayisidir. İkisi
de demo-app seed'inde vardır ama case üretiminin test verisi bloğuna (model girdisi) hiç girmez:
blok, seed'e bayi eklenmeden önceki metinle bayt bayt aynı kalır (REPLAY golden'ları, eval
setleri). Katalog yolu (`testveri.service.blok_metni`) için DB'li test:
`tests/unit/features/testveri/test_katalog.py::test_block_case_girdisi_disi_bayiler_girmez`.
"""

from __future__ import annotations

from typing import Any

from tests.unit.gateway.demo_sources import demo_module, demo_query
from tp_core.features.cases import testdata

# apbayi eklenmeden önceki seed'in bloğundaki bayi satırları (eval setleri bu metinle kuruldu).
BEKLENEN_BAYI_SATIRLARI = [
    '- bayi1 / Demo123! — bayi adı "Merkez Bayi", kredi limiti 2.000,00 TL',
    '- bayi2 / Demo123! — bayi adı "Sahil Bayi", kredi limiti 500,00 TL',
]


def _bayi_satirlari(metin: str) -> list[str]:
    satirlar = metin.splitlines()
    bas = satirlar.index("Test kullanıcıları (bayi):") + 1
    son = satirlar.index("Ürünler (kod · ad · birim fiyat):")
    return satirlar[bas:son]


def test_liste_ve_sorgu_iki_bayiyi_de_disliyor() -> None:
    assert set(testdata.CASE_GIRDISI_DISI) == {"bayi3", "apbayi"}
    sql = testdata.SORGULAR["bayi"]
    assert "NOT IN ('apbayi', 'bayi3')" in sql
    assert testdata.case_girdisi_disi_mi(" APBAYI ") and not testdata.case_girdisi_disi_mi("bayi1")


def test_demo_seed_ap_bayisini_tasir_ama_blok_degismez() -> None:
    """Seed'de apbayi ve bayi3 var; seed'den kurulan blokta yoklar ve bayi satırları aynı."""
    seed_bayileri = {b["kullanici_adi"] for b in demo_module("seed").BAYILER}
    assert {"apbayi", "bayi3"} <= seed_bayileri
    metin = testdata.build_text(lambda sql: [tuple(r) for r in demo_query(sql)])
    assert _bayi_satirlari(metin) == BEKLENEN_BAYI_SATIRLARI
    assert "apbayi" not in metin and "AP Test Bayi" not in metin
    assert "bayi3" not in metin and "Doğrulama Bayi" not in metin


def test_sorgu_suzmese_de_build_text_disliyor() -> None:
    """Süzgeçsiz (ör. eski kayıtlı kaynak) sorgu sonucu da modele bu bayileri taşımaz."""
    tum_bayiler = [tuple(r) for r in demo_query("SELECT kullanici_adi, ad, kredi_limiti FROM bayi")]
    assert {r[0] for r in tum_bayiler} >= {"apbayi", "bayi3"}

    def sorgu(sql: str) -> list[Any]:
        if sql == testdata.SORGULAR["bayi"]:
            return sorted(tum_bayiler)
        return [tuple(r) for r in demo_query(sql)]

    metin = testdata.build_text(sorgu)
    assert _bayi_satirlari(metin) == BEKLENEN_BAYI_SATIRLARI
