# Rencana migrasi psm ke 2.0.0 (bmod v7) — disetujui 2026-12-23

- Record `bmod-psm/` (bmod.toml, roster.toml, help/routing.toml, retired.toml); member `bmod.toml` di 10 skill psm.
- update_source: `github:tjengbudi/prestashop-module/.claude/skills`; versi 2.0.0; tag `psm-v1` ternyata sudah ada (2f07157) dan dibiarkan.
- Pindah ke `bmod-psm/scripts/` (dipasang `bmad setup` ke `_bmad/psm/scripts/`): resolve-psm-config.py, memlog.py, write-agent-rules.py, safe-stop.md.
- Dihapus: folder psm-setup (merge-config, merge-help-csv, cleanup-legacy, apply-runtime-files, setup-status + tes).
- Config: tanya hanya communication_language (user) dan document_output_language (team); 18 setelan lain config_defaults. user_name dibuang.
- Baru: migrate-config.py (jawaban lama -> TOML v7, cadangan, bersihkan blok psm lama).
- install-psm.py: pasang bmod-psm, pindahkan config, buang psm-setup.
- Knowledge base tetap di `_bmad/psm/memory/`; dokumentasikan bahwa `bmad` remove menghapusnya.
- Uji: tes paralel, pemeriksaan Smithy, upgrade penuh di salinan project. Commit di psm-v2, tanpa merge/push.
