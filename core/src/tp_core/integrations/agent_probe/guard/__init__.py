"""Agent Probe Guard entegrasyonu (AP-URUNLESTIRME-ANALIZI v4.1 §5.4; Şerit T).

Modüller:
- `kapsam`: `GUARD_KAPSAMI` izin listesi.
- `kip`: yöntem/proje bazında kip çözümü (`off` | `sim` | `tp` | `http`).
- `t0`: yerel T0a (Temel güvenlik paketi).
- `hazirla`: `GuardClient.prepare()` — TP→AP yükünün tek hazırlama yolu.
- `istemci`: `http` adaptörü (tekil, devre kesicili).
- `motor`: `guard_check` / `guard_mirror` yürütmesi.
- `depo`: append-only `guard_*` tabloları.

Projenin AP kurulum görünümü `integrations.agent_probe.ap_kurulum` (K/H adaptör noktası).
"""
