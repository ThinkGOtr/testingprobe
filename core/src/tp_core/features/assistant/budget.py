"""Asistan bütçe ve sayaç sorguları (AI-ASISTAN-PLANI §6.2, §6.4, §9; K3).

Harcama tek kaynaktan, `ai_call.maliyet`'ten okunur (append-only; REPLAY 0 yazar). Tavanlar v1'de
kod sabitidir (contracts/env.md): asistan günlük $10, kullanıcı günlük $1, kök soru başı $0.50
(otomatik/elle "Daha ayrıntılı" çocukları dahil). Genel günlük tavan `TP_DAILY_BUDGET_USD`.

- **Kök soru**: `ust_mesaj_id`'si boş asistan mesajı. `assistant_deep` hiç üst olmaz; ama sözlük/
  şablon cevabının "Daha ayrıntılı"sı (`assistant`) yeniden incelenebildiğinden zincir iki kademe
  olabilir: kök yukarı, harcama aşağı doğru özyinelemeli bulunur. Soru başı harcama = ağaçtaki
  mesajların `ai_call_id` kökleri + bu köklerin `parent_call_id` turları.
- **Kullanıcı günlük**: `ai_call.ek->>'kullanici_id'` (İlke VIII kişi bağı), UTC günü.
- **Asistan günlük**: `ai_call.amac IN ('assistant', 'assistant_deep', 'assistant_guard')`, UTC
  günü (011 F7: soru/cevap denetim çağrıları asistanın bütçesindendir).
- **Denetim çağrıları** (`assistant_guard`): `ek.kullanici_id` taşır (kullanıcı günlük); soru başı
  harcamaya `asistan_denetim.ai_call_id` ile girer.
- **Sayaçlar** `job` tablosundaki bitmemiş `assistant.answer` işlerinden (iptal edilmiş ama süren iş
  dahil): global sınır 2 × `TP_WORKER_ASISTAN_PARALEL`; kullanıcı başı yalnız `tetik='kullanici'`.
  Global sayım ve ekleme `global_kilit` altında yapılır; API POST ve otomatik yükseltme aynı kilidi
  transaction'ın İLK ifadesi olarak alır (tutarlı kilit sırası → deadlock yok).
- **Saatlik soru hakkı** mesaj tablosundan: kullanıcının `tetik='kullanici'` asistan mesajları, son
  60 dk, iptal/hata dahil; `assistant_deep` 2 sayılır, otomatik çocuklar sayılmaz.

`AsistanBudget` (geçide verilen bütçe; Şerit D2) aynı sorguları kullanır.

Çok proje (TP-COK-PROJE-PLANI §1.1 C, §8.2): kullanıcı günlük, asistan günlük ve saatlik soru
hakkı **kurulum geneli** (maliyet koruması proje sayısıyla katlanmaz); soru başı harcama ve
bekleyen/kapanan iş sayaçları bağlamdaki projenin satırlarıdır. Global iş sınırı ortak asistan
şeridinindir (K1).
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Final

from sqlalchemy import Connection, Engine, TextClause, text

from tp_core.gateway.budget import Budget, InMemorySpendLedger
from tp_core.gateway.errors import BudgetExceeded
from tp_core.proje import pid_param

ASISTAN_GUNLUK_USD: Final = Decimal("10")
KULLANICI_GUNLUK_USD: Final = Decimal("1")
SORU_BASI_USD: Final = Decimal("0.50")
# Otomatik yükseltme ön koşulu: her kalan en az bu kadar (soğuk önekli Sonnet + yeniden isteme).
OTOMATIK_ASGARI_KALAN_USD: Final = Decimal("0.20")
# Kullanıcının günlük kalanı tavanın bu oranının altındaysa otomatik yerine düğme önerilir.
# Bugünkü değerlerle ($1 × %20 = $0.20 = asgari kalan) bu koşul asgari kalanla örtüşür ve
# `kullanici_orani` nedeni hiç görülmez; plan §6.2 ikisini ayrı yazar, tavan büyütülünce ayrışır
# (test_hiz_ve_butce.test_otomatik_kullanici_orani_esigi tavanı $2 yaparak sınar).
OTOMATIK_KULLANICI_ORAN: Final = Decimal("0.20")

SAATLIK_SORU: Final = 30
DERIN_AGIRLIK: Final = 2
KULLANICI_BEKLEYEN: Final = 1
VARSAYILAN_PARALEL: Final = 3

# Dondurma (specs/013 §6.2, K4/K11): son kabul edilen sorudan sonra bu kadar ardışık ciddi güvenlik
# olayı → son olaydan itibaren bu süre boyunca yeni soru 429 `donduruldu`.
DONDURMA_ESIK: Final = 3
DONDURMA_SURE_S: Final = 600

ASISTAN_IS_TURU: Final = "assistant.answer"
# `assistant.answer` işinin kuyruk zaman aşımı (yalnız emniyet; süre sınırı geçitte, 75 sn). Tek
# kaynak: API POST'u, otomatik yükseltme ve `@job_handler` kaydı buradan okur.
IS_ZAMAN_ASIMI_S: Final = 120
ASISTAN_AMACLARI: Final = ("assistant", "assistant_deep")
BITMEMIS_IS: Final = ("queued", "running", "retry")

# İki argümanlı advisory lock ad alanı (`workflow.jobs.IDEMPOTENCY_LOCK_NS` ile çakışmaz).
KILIT_NS: Final = 7_310_017
KILIT_ANAHTARI: Final = "asistan_global"


def _gun_araligi(gun: date | None = None) -> tuple[datetime, datetime]:
    gun = gun or datetime.now(UTC).date()
    bas = datetime.combine(gun, time.min, tzinfo=UTC)
    return bas, bas + timedelta(days=1)


def _dec(deger: object) -> Decimal:
    return Decimal(str(deger or 0))


# ------------------------------------------------------------------ harcama sorguları


def kok_mesaj_id(conn: Connection, mesaj_id: uuid.UUID) -> uuid.UUID | None:
    """Mesajın kök sorusu (`ust_mesaj_id` zincirinin başı); mesaj yoksa None."""
    return conn.execute(
        text(
            "WITH RECURSIVE yukari AS ("
            " SELECT id, ust_mesaj_id, 0 AS derinlik FROM asistan_mesaj"
            " WHERE id = :m AND project_id = :pid"
            " UNION ALL"
            " SELECT a.id, a.ust_mesaj_id, y.derinlik + 1 FROM asistan_mesaj a"
            " JOIN yukari y ON a.id = y.ust_mesaj_id"
            " WHERE y.derinlik < 10 AND a.project_id = :pid) "
            "SELECT id FROM yukari ORDER BY derinlik DESC LIMIT 1"
        ),
        pid_param(m=mesaj_id),
    ).scalar_one_or_none()


def soru_harcamasi_usd(conn: Connection, kok_id: uuid.UUID) -> Decimal:
    """Kök soru + alt mesajlarının (`ust_mesaj_id` ağacı) `ai_call` kökleri ve turları."""
    return _dec(
        conn.execute(
            text(
                "WITH RECURSIVE agac AS ("
                " SELECT id, ai_call_id, 0 AS derinlik FROM asistan_mesaj"
                " WHERE id = :k AND project_id = :pid"
                " UNION ALL"
                " SELECT a.id, a.ai_call_id, g.derinlik + 1 FROM asistan_mesaj a"
                " JOIN agac g ON a.ust_mesaj_id = g.id"
                " WHERE g.derinlik < 10 AND a.project_id = :pid), "
                "kokler AS (SELECT ai_call_id FROM agac WHERE ai_call_id IS NOT NULL "
                " UNION SELECT d.ai_call_id FROM asistan_denetim d"
                " WHERE d.ai_call_id IS NOT NULL AND d.project_id = :pid"
                " AND d.mesaj_id IN (SELECT id FROM agac)) "
                "SELECT COALESCE(SUM(maliyet), 0) FROM ai_call "
                "WHERE project_id = :pid AND (id IN (SELECT ai_call_id FROM kokler) "
                "   OR parent_call_id IN (SELECT ai_call_id FROM kokler))"
            ),
            pid_param(k=kok_id),
        ).scalar_one()
    )


def _kurulum_geneli(sql: str) -> TextClause:
    """Kurulum geneli (tüm projeler) maliyet/hak sorgusu (TP-COK-PROJE-PLANI §1.1 C, §8.2).

    Kullanıcı ve asistan günlük tavanları, saatlik soru hakkı maliyet korumasıdır: proje sayısıyla
    katlanmamalı (hız kovalarının `_kurulum` kuralıyla aynı). ORM filtresi ham SQL'e uygulanmaz;
    kaçış bayrağı yalnız dinamik denetime "bilerek tüm projeler" der.
    """
    return text(sql).execution_options(tum_projeler=True)


def kullanici_gunluk_usd(
    conn: Connection, kullanici_id: uuid.UUID, gun: date | None = None
) -> Decimal:
    bas, bit = _gun_araligi(gun)
    return _dec(
        conn.execute(
            _kurulum_geneli(
                "SELECT COALESCE(SUM(maliyet), 0) FROM ai_call "
                "WHERE olusturma >= :bas AND olusturma < :bit AND ek->>'kullanici_id' = :k"
            ),
            {"bas": bas, "bit": bit, "k": str(kullanici_id)},
        ).scalar_one()
    )


def asistan_gunluk_usd(conn: Connection, gun: date | None = None) -> Decimal:
    bas, bit = _gun_araligi(gun)
    return _dec(
        conn.execute(
            _kurulum_geneli(
                "SELECT COALESCE(SUM(maliyet), 0) FROM ai_call "
                "WHERE olusturma >= :bas AND olusturma < :bit "
                "AND amac IN ('assistant', 'assistant_deep', 'assistant_guard') "
                # AP kovası (v4.1 §5.4a) ayrıdır: AP çağrıları kullanıcıların payını tüketmez.
                "AND COALESCE(ek->>'tetik', '') <> 'ap'"
            ),
            {"bas": bas, "bit": bit},
        ).scalar_one()
    )


# ------------------------------------------------------------------ AP bütçe kovası (§5.4a)
# `ai_call.ek.tetik='ap'`: proje başına günlük tavan (öneri karar: $5), kullanıcı haklarından
# (günlük $1, soru başı, saatlik) düşmez ve kurulumun genel günlük tavanını TÜKETMEZ (kod-tur1 Ö7:
# genel tavan hesabı `genel_harcama_usd` AP satırlarını saymaz). AP işleri düşük öncelikli
# (`yuk.oncelik='dusuk'`; `workflow.jobs.claim` önce kullanıcı işlerini alır) ve çalışan
# kapasitesinin en çok %25'ini tutar: `floor(paralel × 0.25)` yuva. `paralel < 4` iken pay 0'dır:
# AP işi yalnız asistan şeridi boştayken (bitmemiş kullanıcı işi yokken) tek iş olarak kabul edilir.
# Org başına adalet (Ö13, SaaS): bir org AP yuvalarının en çok yarısını (en az 1) tutabilir;
# iş yükünde `org_id` taşınır. K-19: tavan kontrolünde uçuştaki AP işleri iş başına
# `AP_IS_REZERV_USD` ile rezerve sayılır (önce-kontrol-sonra-harcama yarışına üst sınır).
AP_TETIK: Final = "ap"
AP_PROJE_GUNLUK_USD: Final = Decimal("5")
AP_GLOBAL_PAY: Final = Decimal("0.25")
AP_IS_REZERV_USD: Final = SORU_BASI_USD
AP_ONCELIK: Final = "dusuk"


def ap_proje_gunluk_usd(conn: Connection, gun: date | None = None) -> Decimal:
    """Bağlamdaki projenin bugünkü AP kovası harcaması (`ek.tetik='ap'`)."""
    bas, bit = _gun_araligi(gun)
    return _dec(
        conn.execute(
            text(
                "SELECT COALESCE(SUM(maliyet), 0) FROM ai_call WHERE project_id = :pid "
                "AND olusturma >= :bas AND olusturma < :bit AND ek->>'tetik' = 'ap'"
            ),
            pid_param(bas=bas, bit=bit),
        ).scalar_one()
    )


def ap_proje_ucusta(conn: Connection) -> int:
    """Bağlamdaki projenin bitmemiş AP tetikli asistan işleri (rezervasyon için)."""
    return int(
        conn.execute(
            text(
                "SELECT count(*) FROM job WHERE project_id = :pid AND tur = :t "
                "AND durum IN ('queued','running','retry') AND yuk->>'tetik' = 'ap'"
            ),
            pid_param(t=ASISTAN_IS_TURU),
        ).scalar_one()
    )


def ap_proje_rezervli_usd(conn: Connection) -> Decimal:
    """Bugünkü AP harcaması + uçuştaki AP işlerinin rezervi (K-19)."""
    return ap_proje_gunluk_usd(conn) + AP_IS_REZERV_USD * ap_proje_ucusta(conn)


def ap_global_pay() -> int:
    """AP işlerinin aynı anda tutabileceği asistan yuvası: çalışan sayısının %25'i (aşağı yuvarlama;
    `paralel < 4` iken 0 → yalnız şerit boştayken tek iş, `ap_kabul`)."""
    return int(Decimal(paralel()) * AP_GLOBAL_PAY)


def ap_org_pay() -> int:
    """Bir org'un tutabileceği AP yuvası (Ö13): payın yarısı, en az 1."""
    return max(1, ap_global_pay() // 2)


def ap_bekleyen(conn: Connection, org_id: str | None = None) -> int:
    """Bitmemiş AP tetikli `assistant.answer` işleri (kurulum geneli; şerit ortak). `org_id`
    verilirse yalnız o org'un işleri (`yuk.org_id`)."""
    return int(
        conn.execute(
            _kurulum_geneli(
                "SELECT count(*) FROM job WHERE tur = :t AND durum IN ('queued','running','retry') "
                "AND yuk->>'tetik' = 'ap' AND (CAST(:o AS text) IS NULL OR yuk->>'org_id' = :o)"
            ),
            {"t": ASISTAN_IS_TURU, "o": org_id},
        ).scalar_one()
    )


def ap_kabul(conn: Connection, org_id: str | None) -> bool:
    """Yeni AP işi kabul edilebilir mi (çağıran `global_kilit` altında)."""
    pay = ap_global_pay()
    toplam = ap_bekleyen(conn)
    if pay <= 0:
        # Küçük şerit: yalnız boştayken tek AP işi (gerçek kullanıcılar önceliklidir).
        return toplam == 0 and global_bekleyen(conn) == 0
    if toplam >= pay:
        return False
    return org_id is None or ap_bekleyen(conn, org_id) < ap_org_pay()


def genel_harcama_usd(conn: Connection, gun: date | None = None) -> Decimal:
    """Genel günlük tavana sayılan harcama: kurulum geneli, AP kovası (`ek.tetik='ap'`) HARİÇ
    (`workflow.budget.daily_spend_usd`; geçidin iş akışı bütçesiyle aynı kaynak)."""
    from tp_core.workflow.budget import daily_spend_usd

    return _dec(daily_spend_usd(conn, gun))


def genel_gunluk_sinir_usd() -> Decimal:
    from tp_core.config import get_settings

    return _dec(get_settings().daily_budget_usd)


@dataclass(frozen=True)
class Kalanlar:
    """Tavan − harcama (negatif olabilir). `soru` kök verilmediyse None."""

    kullanici: Decimal
    asistan: Decimal
    genel: Decimal
    soru: Decimal | None = None

    def asilan(self) -> str | None:
        """İlk tükenen kapsam (`kullanici` | `asistan` | `genel` | `soru`) ya da None."""
        for ad in ("soru", "kullanici", "asistan", "genel"):
            deger = getattr(self, ad)
            if deger is not None and deger <= 0:
                return ad
        return None


def kalanlar(
    conn: Connection, kullanici_id: uuid.UUID, *, kok_id: uuid.UUID | None = None
) -> Kalanlar:
    return Kalanlar(
        kullanici=KULLANICI_GUNLUK_USD - kullanici_gunluk_usd(conn, kullanici_id),
        asistan=ASISTAN_GUNLUK_USD - asistan_gunluk_usd(conn),
        genel=genel_gunluk_sinir_usd() - genel_harcama_usd(conn),
        soru=None if kok_id is None else SORU_BASI_USD - soru_harcamasi_usd(conn, kok_id),
    )


BUTCE_METINLERI: Final = {
    "soru": "Bu soru için ayrılan bütçe doldu.",
    "kullanici": "Bugünkü asistan kullanım bütçeniz doldu; yarın yeniden deneyin.",
    "asistan": "Asistanın bugünkü bütçesi doldu; yarın yeniden deneyin.",
    "genel": "Günlük AI bütçesi doldu; yarın yeniden deneyin.",
}


def butce_on_kontrol(
    conn: Connection, kullanici_id: uuid.UUID, *, kok_id: uuid.UUID | None = None
) -> str | None:
    """API POST ön kontrolü: tükenen kapsam (harcama ≥ tavan) ya da None."""
    return kalanlar(conn, kullanici_id, kok_id=kok_id).asilan()


# ------------------------------------------------------------------ sayaçlar ve kilit


def global_kilit(conn: Connection) -> None:
    """Asistan sayaçlarının transaction kilidi (API POST ve otomatik yükseltme; İLK ifade)."""
    conn.execute(
        text("SELECT pg_advisory_xact_lock(:ns, hashtext(:k))"),
        {"ns": KILIT_NS, "k": KILIT_ANAHTARI},
    )


def paralel() -> int:
    try:
        n = int(os.environ.get("TP_WORKER_ASISTAN_PARALEL", "") or VARSAYILAN_PARALEL)
    except ValueError:
        n = VARSAYILAN_PARALEL
    return max(1, n)


def global_sinir() -> int:
    return 2 * paralel()


def global_bekleyen(conn: Connection, *, haric_is: uuid.UUID | None = None) -> int:
    """Bitmemiş kullanıcı/otomatik `assistant.answer` işleri; `haric_is` çağıranın kendi işi.

    AP tetikli işler SAYILMAZ (kod-tur1 Ö7): kendi payları vardır (`ap_kabul`) ve kullanıcıların
    kuyruk hakkını düşürmezler."""
    return int(
        conn.execute(
            text(
                "SELECT count(*) FROM job WHERE tur = :t AND durum IN ('queued','running','retry') "
                "AND COALESCE(yuk->>'tetik', '') <> 'ap' "
                "AND (CAST(:h AS uuid) IS NULL OR id <> CAST(:h AS uuid))"
            ),
            {"t": ASISTAN_IS_TURU, "h": haric_is},
        ).scalar_one()
    )


# Yükteki `mesaj_id` → uuid; kolon tarafı dönüştürülmez ki `asistan_mesaj` PK indeksi kullanılsın.
# CASE, geçersiz/boş kimlikte (`""`) dönüştürme hatası yerine NULL verir (değerlendirme sırası
# WHERE'de garanti değil; başka tetikli işler de aynı satırlarda taranır).
_YUK_MESAJ = (
    "(CASE WHEN j.yuk->>'mesaj_id' ~* "
    "'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' "
    "THEN (j.yuk->>'mesaj_id')::uuid END)"
)


def kullanici_bekleyen(conn: Connection, kullanici_id: uuid.UUID) -> int:
    """Kullanıcının bitmemiş, kendi tetiklediği (`tetik='kullanici'`) asistan işleri.

    Mesajı zaten son durumda (`done`/`error`) olan iş sayılmaz: cevap kendi transaction'ında
    yazılır, iş ise ayrı transaction'da `complete` olur; arada gelen yeni soru yanlışlıkla
    `bekleyen_var` almasın. `iptal` sayılır (iş tur başında durana dek kapanıyor; §9)."""
    return int(
        conn.execute(
            text(
                "SELECT count(*) FROM job j WHERE j.tur = :t AND j.project_id = :pid "
                "AND j.durum IN ('queued','running','retry') "
                "AND j.yuk->>'kullanici_id' = :k AND j.yuk->>'tetik' = 'kullanici' "
                "AND NOT EXISTS (SELECT 1 FROM asistan_mesaj m "
                "WHERE m.id = " + _YUK_MESAJ + " AND m.project_id = :pid "
                "AND m.durum IN ('done','error'))"
            ),
            pid_param(t=ASISTAN_IS_TURU, k=str(kullanici_id)),
        ).scalar_one()
    )


def kullanici_kapanan(conn: Connection, kullanici_id: uuid.UUID) -> int:
    """`kullanici_bekleyen` içinde mesajı zaten `iptal` olan (durdurulmuş ama hâlâ kapanan) işler.

    Koşan cevap iptal edilince iş geçitte tur başında durur; o ana dek kullanıcı sayacında kalır
    (§9). API bu durumda 409 `bekleyen_var` metnini "kapanıyor" olarak açıklar."""
    return int(
        conn.execute(
            text(
                "SELECT count(*) FROM job j JOIN asistan_mesaj m ON m.project_id = :pid AND m.id = "
                + _YUK_MESAJ
                + " "
                "WHERE j.tur = :t AND j.project_id = :pid "
                "AND j.durum IN ('queued','running','retry') "
                "AND j.yuk->>'kullanici_id' = :k AND j.yuk->>'tetik' = 'kullanici' "
                "AND m.durum = 'iptal'"
            ),
            pid_param(t=ASISTAN_IS_TURU, k=str(kullanici_id)),
        ).scalar_one()
    )


def saatlik_soru(conn: Connection, kullanici_id: uuid.UUID) -> int:
    """Son 60 dk'daki soru hakkı kullanımı (iptal/hata dahil; derin 2; otomatik hariç)."""
    return int(
        conn.execute(
            _kurulum_geneli(
                "SELECT COALESCE(SUM(CASE WHEN amac = 'assistant_deep' THEN :d ELSE 1 END), 0) "
                "FROM asistan_mesaj WHERE kullanici_id = :k AND rol = 'assistant' "
                "AND tetik = 'kullanici' AND olusturma > now() - interval '1 hour'"
            ),
            {"k": kullanici_id, "d": DERIN_AGIRLIK},
        ).scalar_one()
    )


def kalan_soru(conn: Connection, kullanici_id: uuid.UUID) -> int:
    return max(0, SAATLIK_SORU - saatlik_soru(conn, kullanici_id))


# ------------------------------------------------------------------ otomatik yükseltme


@dataclass(frozen=True)
class OtomatikKarar:
    """`yukselt` False ise `neden` (kayıt/ölçüm için sabit kod) ve düğme kartta kalır."""

    yukselt: bool
    neden: str | None = None


def otomatik_on_kosul(
    conn: Connection,
    kullanici_id: uuid.UUID,
    kok_id: uuid.UUID,
    *,
    mevcut_is: uuid.UUID | None = None,
    kalan: Kalanlar | None = None,
) -> OtomatikKarar:
    """§6.2 ön koşulları (hepsi). `global_kilit` alınmış transaction'da çağrılmalıdır.

    `mevcut_is`: üst mesajın hâlâ `running` görünen kendi işi global sayımdan düşülür.
    `kalan`: kilitten ÖNCE okunmuş bütçe kalanları (`kalanlar`; `ai_call` toplamları kilit
    altında koşmasın — global kilit her API POST'u bekletir). Verilmezse burada okunur.
    """
    k = kalan if kalan is not None else kalanlar(conn, kullanici_id, kok_id=kok_id)
    asgari = OTOMATIK_ASGARI_KALAN_USD
    if k.kullanici < asgari:
        return OtomatikKarar(False, "kullanici_kalani")
    if k.asistan < asgari:
        return OtomatikKarar(False, "asistan_kalani")
    if k.genel < asgari:
        return OtomatikKarar(False, "genel_kalani")
    if k.soru is not None and k.soru < asgari:
        return OtomatikKarar(False, "soru_kalani")
    if k.kullanici < KULLANICI_GUNLUK_USD * OTOMATIK_KULLANICI_ORAN:
        return OtomatikKarar(False, "kullanici_orani")
    if global_bekleyen(conn, haric_is=mevcut_is) >= global_sinir():
        return OtomatikKarar(False, "global_dolu")
    return OtomatikKarar(True)


# ------------------------------------------------------------------ geçit bütçesi


class AsistanBudget(Budget):
    """Geçide verilen bütçe (`build_gateway(budget=)`): her çağrıdan önce asistan tavanları.

    `check` kök soru, kullanıcı günlük, asistan günlük ve genel günlük tavanları `ai_call`'dan
    okur (koşan mesajın önceki turları dahil; `ai_call_id` iş başında yazılır). `charge` bir şey
    yazmaz: maliyet geçidin `ai_call` satırındadır. İş akışı tavanı asistanda kullanılmaz.
    """

    def __init__(
        self,
        engine: Engine,
        *,
        kullanici_id: uuid.UUID,
        kok_id: uuid.UUID,
        genel_sinir_usd: Callable[[], Decimal] = genel_gunluk_sinir_usd,
    ) -> None:
        super().__init__(
            workflow_cap_usd=float(SORU_BASI_USD),
            daily_cap_usd=float(ASISTAN_GUNLUK_USD),
            ledger=InMemorySpendLedger(),
        )
        self._engine = engine
        self.kullanici_id = kullanici_id
        self.kok_id = kok_id
        self._genel_sinir = genel_sinir_usd

    def check(self, workflow_id: uuid.UUID | None, estimate_usd: float = 0.0) -> None:
        tahmin = _dec(estimate_usd)
        with self._engine.connect() as conn:
            olcumler = (
                ("soru başı", soru_harcamasi_usd(conn, self.kok_id), SORU_BASI_USD),
                (
                    "kullanıcı günlük",
                    kullanici_gunluk_usd(conn, self.kullanici_id),
                    KULLANICI_GUNLUK_USD,
                ),
                ("asistan günlük", asistan_gunluk_usd(conn), ASISTAN_GUNLUK_USD),
                ("günlük", genel_harcama_usd(conn), self._genel_sinir()),
            )
        for kapsam, harcanan, tavan in olcumler:
            if harcanan + tahmin >= tavan:
                raise BudgetExceeded(kapsam, float(harcanan), float(tavan))

    def charge(self, workflow_id: uuid.UUID | None, cost_usd: float) -> None:
        """Bilerek boş: maliyet `ai_call.maliyet`'e satırla birlikte yazılır."""


class ApBudget(Budget):
    """AP çağrısının geçit bütçesi: proje AP günlük tavanı + genel günlük tavan (saygı).

    Kullanıcı günlük, soru başı ve asistan günlük (kullanıcı payı) tavanları UYGULANMAZ ve AP
    harcaması onlara sayılmaz (`ek.tetik='ap'`, gizli sistem hesabının `kullanici_id`'si). Genel
    tavan doluysa AP de durur, ama AP harcaması genel tavanı tüketmez (`genel_harcama_usd`)."""

    def __init__(
        self,
        engine: Engine,
        *,
        kok_id: uuid.UUID | None = None,
        genel_sinir_usd: Callable[[], Decimal] = genel_gunluk_sinir_usd,
    ) -> None:
        super().__init__(
            workflow_cap_usd=float(AP_PROJE_GUNLUK_USD),
            daily_cap_usd=float(AP_PROJE_GUNLUK_USD),
            ledger=InMemorySpendLedger(),
        )
        self._engine = engine
        self.kok_id = kok_id
        self._genel_sinir = genel_sinir_usd

    def check(self, workflow_id: uuid.UUID | None, estimate_usd: float = 0.0) -> None:
        tahmin = _dec(estimate_usd)
        with self._engine.connect() as conn:
            olcumler = (
                ("AP günlük", ap_proje_gunluk_usd(conn), AP_PROJE_GUNLUK_USD),
                ("günlük", genel_harcama_usd(conn), self._genel_sinir()),
            )
        for kapsam, harcanan, tavan in olcumler:
            if harcanan + tahmin >= tavan:
                raise BudgetExceeded(kapsam, float(harcanan), float(tavan))

    def charge(self, workflow_id: uuid.UUID | None, cost_usd: float) -> None:
        """Bilerek boş: maliyet `ai_call.maliyet`'e satırla birlikte yazılır."""
