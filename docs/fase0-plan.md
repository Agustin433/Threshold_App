# Fase 0: separar el motor de Streamlit (mapa y plan)

Estado: **aprobado el 18/12/2026** (decisiones en §8). Este documento no mueve ni cambia código.
Base: `main` en `1a69577` (PR #69, posterior a `845c05b`). Mediciones del
18/12/2026 en un contenedor Linux, Python 3.13, `requirements.txt` del repo.

Objetivo de la fase: la lógica (sRPE, ACWR EWMA, cobertura de RPE, wellness,
z-scores, perfiles, alertas, semana de referencia, reportes PDF/Excel) queda en
un paquete Python importable **sin Streamlit**, y Streamlit la usa. Ningún
número, texto ni PDF cambia. Fuera de alcance: login, planificación, páginas,
FastAPI, React, cambios de base de datos.

---

## 0. Resumen en diez líneas

1. **El punto de partida es mejor de lo que parece.** 35 de 47 archivos de
   `modules/` (contando `__init__`), los 6 de `charts/` y `local_store.py` ya
   importan sin Streamlit instalado: lo verifiqué en un entorno sin el paquete `streamlit`. `derived_cache`
   importa Streamlit de forma diferida y ya funciona sin él (sin caché).
2. **Los 12 que fallan** son: `history_manager`, `history_mode`, `history_view`,
   `hoy_component`, `journey_component`, `myjump_view`, `page_state`,
   `page_visuals`, `persistence_guard`, `plyo_catalog_view`, `remote_store`, `ui_theme`.
3. **`remote_store` es la llave**: solo usa `st.secrets` (con fallback a variables
   de entorno que ya existe). Al sacarle `import streamlit`, desaparece la única
   dependencia de la capa de datos.
4. **app.py: 176 funciones = 40 cálculo puro (a) + 48 cálculo con estado (b) +
   48 pantalla (c) + 40 código muerto.** El muerto son 26 funciones que app.py
   redefine más abajo con la versión de `modules/` (p. ej. `parse_jump_eval =
   shared_parse_jump_eval`), 6 sin ninguna referencia y 8 helpers que solo usan
   las muertas.
5. Hay **~1.460 líneas de lógica fuera de funciones** en app.py (barra lateral y
   vista Reportes, código a nivel de módulo). Es el bloque más caro de separar.
6. **Restricción dura de los tests**: 13 tests leen el texto de `app.py` y fijan
   cadenas exactas, 5 leen archivos de `modules/` por ruta, y hay ~90
   `mock.patch.object` sobre módulos de `modules/`. Por eso **no propongo mover
   físicamente `modules/` en la fase 0** (ver §4): rompería tests existentes.
7. Paquete propuesto: `threshold_engine/` (nuevo) para adaptadores (reloj,
   config/datos, caché) y para la lógica que sale de app.py. `modules/`, `charts/`
   y `local_store.py` se declaran parte del motor donde están.
8. Plan: **12 PRs después de este**, el primero solo agrega redes de seguridad
   (tests nuevos y escenarios de huella), sin mover nada.
9. Riesgo principal: la huella actual **no mira las imágenes del PDF ni el Excel**,
   y los módulos que leen Supabase **se tragan en silencio** un `ImportError`.
   Propongo cerrar ambos huecos en el PR 1.
10. Servicio: el motor sin Streamlit pesa ~190 MB instalado (~49 MB comprimido).
    Con Chromium para kaleido suma ~280-390 MB. **El PDF con gráficos no entra
    cómodo en un serverless tipo zip**; sí en un contenedor (§7).

---

## 1. Inventario de módulos

Método: AST de cada archivo (imports y usos de `st.*`), más una importación real
de cada módulo en un entorno **sin Streamlit instalado** (`/tmp/venv_engine`).
"Importa sin ST" = la importación funcionó ahí.

Leyenda de clase: **Lógica** (sin pantalla), **Pantalla**, **Mezcla**.

### 1.1 `modules/` (47 archivos con `__init__`)

| Archivo | Líneas | Clase | Streamlit que usa | Importa sin ST | Notas |
|---|---:|---|---|---|---|
| alerts.py | 687 | Lógica | — | sí | Usa `app_clock`, `week_scope`. |
| app_clock.py | 63 | Lógica | — | sí | Único lector del reloj. Estado global `_frozen_utc`. |
| app_version.py | 48 | Lógica | — | sí | `lru_cache` del hash de git. |
| athlete_journey.py | 260 | Lógica | — | sí | Depende de `report_generator`. |
| athlete_names.py | 112 | Lógica | — | sí | `lru_cache(8192)` de normalización. |
| athlete_profile.py | 647 | Lógica | — | sí | |
| athlete_report.py | 1170 | Lógica | — | sí | Payload del PDF atleta. |
| data_loader.py | 2594 | Lógica | — | sí | Parsers de TeamBuildr, plataforma, PDF de notas. Recibe bytes. |
| data_quality.py | 598 | Lógica | — | sí | |
| derived_cache.py | 264 | Mezcla | `session_state` (import diferido) | **sí** | Firma pura + almacenamiento en sesión. Sin contexto de Streamlit no cachea. Ver §3.1. |
| evaluation_registry.py | 87 | Lógica | — | sí | |
| evaluation_rules.py | 1128 | Lógica | — | sí | Un test lee este archivo por ruta. |
| evaluation_sources.py | 125 | Lógica | — | sí | |
| force_time_analysis.py | 763 | Lógica | — | sí | Un test lee este archivo por ruta. |
| history_manager.py | 282 | Mezcla | `import streamlit` sin uso directo; usa `page_state` | no | Reemplazo/backup de historial (lógica) + refresco de sesión. |
| history_mode.py | 60 | Pantalla | `session_state`, `radio` | no | |
| history_view.py | 288 | Pantalla | widgets, `session_state`, `rerun` | no | |
| hoy_component.py | 223 | Mezcla | `components.v2` | no | `panel_alerts`, `hoy_title`, `short_athlete_name` son lógica pura en el mismo archivo que el componente. Un test lee su texto. |
| involution_parser.py | 209 | Lógica | — | sí | |
| journey_component.py | 290 | Pantalla | `components.v2`, `session_state` | no | Un test lee su texto. |
| jump_analysis.py | 3487 | Lógica | — | sí | Usa `derived_cache` (diferido). |
| load_monitoring.py | 928 | Lógica | — | sí | sRPE, ACWR EWMA, monotonía. |
| measurement_eras.py | 142 | Lógica | — | sí | |
| metrics.py | 248 | Lógica | — | sí | |
| myjump.py | 846 | Lógica + E/S | — | sí | Lee/escribe store local y **Supabase en import diferido** (ver riesgo R5). |
| myjump_view.py | 308 | Pantalla | widgets, `session_state` (32), `fragment` | no | |
| page_state.py | 712 | Mezcla | `session_state` (133) | no | Orquesta la hidratación y **calcula el estado de carga** (`build_load_models`, `build_weekly_summaries`) dentro de `ensure_load_state`. Ver PR 10. |
| page_visuals.py | 65 | Pantalla | `markdown`, `info`, `caption` | no | |
| persistence_guard.py | 163 | Mezcla | `session_state`, `error` | no | Mensajes de falla (lógica) + banners. Ya acepta `state=` por parámetro. |
| plyo_catalog.py | 431 | Lógica + E/S | — | sí | Igual que myjump: Supabase diferido, además **escribe** CSV en el store al leer remoto. |
| plyo_catalog_view.py | 102 | Pantalla | `data_editor`, widgets | no | |
| professional_summary.py | 486 | Lógica | — | sí | |
| reference_engine.py | 383 | Lógica | — | sí | |
| remote_store.py | 864 | Lógica + E/S | **solo `st.secrets`** (2 usos, con fallback a `os.getenv`) | no | La única razón por la que falla es `import streamlit` arriba. |
| report_force_time.py | 290 | Lógica | — | sí | Un test lee este archivo por ruta. |
| report_generator.py | 14169 | Lógica + render | — | sí | PDF (reportlab), Excel (openpyxl), PNG (plotly+kaleido, diferido). Estado global: `_kaleido_state`, `LAST_PROFESSIONAL_INDEX`, `LAST_PROFESSIONAL_SUMMARY_CHARTS`. |
| report_messages.py | 109 | Lógica | — | sí | |
| rpe_coverage.py | 714 | Lógica | — | sí | Fuente única de la cobertura (CLAUDE.md). |
| strength_estimates.py | 182 | Lógica | — | sí | |
| strength_quadrant.py | 443 | Lógica + E/S | — | sí | Metas: local + Supabase diferido (riesgo R5). |
| study_references.py | 259 | Lógica | — | sí | |
| text_keys.py | 34 | Lógica | — | sí | |
| ui_theme.py | 512 | Pantalla | `set_page_config`, `cache_resource`, `markdown`, `metric` | no | Tema visual (CLAUDE.md). Se queda. |
| week_scope.py | 84 | Lógica | — | sí | Semana de referencia (CLAUDE.md). |
| wellness_scales.py | 30 | Lógica | — | sí | |
| zscore_sources.py | 400 | Lógica | — | sí | |

Corrección al "estado conocido" del pedido: la lista de 13 que importan
Streamlit es correcta a nivel de texto, pero **`derived_cache` no falla sin
Streamlit** (lo importa dentro de una función con `try`), y `history_manager`
importa Streamlit pero no lo usa: falla por `page_state` y `remote_store`.

### 1.2 `charts/` (6 archivos)

Todos son **lógica de presentación sin Streamlit**: construyen figuras plotly y
las usan tanto el dashboard como el PDF. Importan sin ST. Para el motor son
parte del PDF, así que viajan con él.

| Archivo | Líneas | Depende de |
|---|---:|---|
| athlete_charts.py | 298 | report_charts |
| dashboard_charts.py | 989 | jump_analysis |
| load_charts.py | 999 | data_loader, plyo_catalog, strength_estimates, wellness_scales |
| professional_summary_charts.py | 86 | report_charts |
| quadrant_charts.py | 358 | strength_quadrant |
| report_charts.py | 595 | load_monitoring, wellness_scales |

### 1.3 `local_store.py` (1680 líneas)

**Lógica + E/S de disco, sin Streamlit.** Lee `THRESHOLD_STORE_DIR` **al
importarse** (`STORE_DIR` es global de módulo), usa `app_now/app_today` y el
caché derivado (diferido). Para un servicio con un solo store alcanza con la
variable de entorno. Un store por cliente (multi-tenant) no entra en la fase 0.

---

## 2. Inventario de app.py

7.949 líneas, **176 funciones de nivel superior**, 290 apariciones de
`st.session_state`. Clasificación por AST (usos de `st.*`, llamadas a
`app_today/app_now`, E/S del store, `page_state`, `derived_cache`) con cierre
transitivo (si una función llama a una (b), es (b); si llama a pantalla, es (c)),
revisada a mano.

| Clase | Funciones | Líneas |
|---|---:|---:|
| (a) cálculo puro, se mueve tal cual | 40 | ~620 |
| (b) cálculo que necesita estado/reloj/E/S por parámetro | 48 | ~1.100 |
| (c) pantalla, se queda | 48 | ~2.760 |
| Muerto (redefinido o sin uso) | 40 | ~710 |
| Código fuera de funciones (sidebar 3.811–4.922, vistas 7.594–7.949) | — | ~1.460 |

### 2.1 (a) Cálculo puro

Marcadas **[UI]**: son puras pero de formato visual; propongo que se queden en
app.py (moverlas no le sirve al servicio).

| Línea | Función | Qué calcula | Depende de |
|---:|---|---|---|
| 385 | `_find_brand_asset` [UI] | Ruta del logo según tipo | sistema de archivos |
| 393 | `_load_page_icon` [UI] | Ícono de la página | PIL |
| 1551 | `_safe_float` | Convierte a float tolerando basura | — |
| 1585 | `_brand_icon_markup` [UI] | HTML del ícono | — |
| 1790 | `_format_eval_date` [UI] | Fecha dd/mm/aaaa | pandas |
| 1795 | `_format_force_time_metric` [UI] | Formato de métrica force-time | — |
| 1803 | `_format_force_time_side_label` [UI] | Etiqueta de lado | — |
| 1976 | `_build_chart_theme` [UI] | Tema plotly del dashboard | — |
| 1989 | `_bind_chart` [UI] | Aplica el tema a un chart de `charts/` | `_build_chart_theme` |
| 2148 | `_shared_athlete_today_tiles` | "Tus números hoy" con el mismo historial que el PDF atleta | `athlete_report.today_tiles`, `report_generator._professional_jump_history` |
| 2303 | `_report_time_window_label` | Rango de fechas cubierto por los datos del reporte | dict de estado |
| 2333 | `_format_debug_timestamp` [UI] | Formato de diagnóstico | — |
| 2347 | `_format_debug_value` [UI] | idem | — |
| 2353 | `_format_debug_seconds` [UI] | idem | — |
| 2653 | `_dataset_detail_text` [UI] | Texto de detalle de un dataset | — |
| 2664 | `_completion_has_athlete_column` | Si el reporte de completion trae atleta | DataFrame |
| 2673 | `_completion_options` | Atletas elegibles en completion | DataFrame |
| 2682 | `_completion_view_df` | Completion de un atleta o equipo | `metrics` |
| 2703 | `_completion_detail_df` | Detalle de completion por sesión | DataFrame |
| 2738 | `_overview_loaded` | Si un DataFrame tiene datos | — |
| 2742 | `_overview_weekly_frame` | Normaliza `week_start` de una tabla semanal | pandas |
| 2750 | `_normalize_weekly_frame` | Igual, conserva `is_current_week` (ver R7) | pandas |
| 2767 | `_hoy_reference_week` | Semana de referencia de Hoy (última cerrada con datos) | `week_scope` |
| 2776 | `_overview_week_row` | Fila de `weekly_team` de una semana | `_overview_weekly_frame` |
| 2827 | `_shared_load_readouts` | `athlete_load_readout` por atleta, cada uno con su copia del estado | `report_generator` |
| 2895 | `_is_number_text` [UI] | Si un texto es número | — |
| 3014 | `_overview_number` [UI] | Formato numérico de tarjetas | — |
| 3188 | `_overview_card_markup` [UI] | HTML de tarjeta | — |
| 3229 | `_uploaded_file_hash` | Hash del archivo subido | objeto `UploadedFile` (duck typing) |
| 3277 | `_format_week_label` | Etiqueta "semana del …" | `week_scope` |
| 3547 | `_upload_contract_rows` [UI] | Tabla de contratos de carga | `UPLOAD_CONTRACTS` |
| 3635 | `_build_manual_evaluation_record` | Arma un registro de evaluación manual con forma de parser | `evaluation_sources` |
| 3665 | `_evaluation_metric_fields` | Campos con métrica de un registro | — |
| 4923 | `_development_profile_counts` | Atletas por cuadrante del mapa y perfil de reactividad | `jump_analysis`, `report_generator` |
| 5059 | `_decision_volume_distribution` | Bloque "Distribución de volumen" de Hoy | DataFrames semanales |
| 5182 | `_decision_normalize_weekly_frame` | Normaliza tabla semanal (tercera variante, R7) | pandas |
| 5190 | `_decision_week_slice` | Filas de una semana | idem |
| 5199 | `_decision_is_rtp_flag` | Si un valor marca RTP | — |
| 5304 | `_decision_selected_week` | Semana que muestra el selector de Hoy | `week_scope` |
| 7414 | `_athlete_profile_lookup` | Índice nombre → perfil | DataFrame |

Para el servicio interesan 24 de estas 40; las otras 16 son [UI].

### 2.2 (b) Cálculo que necesita datos por parámetro

Etiquetas: **SS** = lee/escribe `st.session_state`; **R** = reloj
(`app_today/app_now`); **IO** = store local o Supabase; **PS** = `page_state`;
**C** = `derived_cache`. Ninguna función de app.py usa `st.secrets` directamente.

| Línea | Función | Qué calcula | Depende de |
|---:|---|---|---|
| 1188 | `rename_evaluation_athlete_remote` | Renombra un atleta en evaluaciones de Supabase | IO |
| 2113 | `_report_data_state` | Recorta el estado a las claves que leen los reportes | dict de estado |
| 2128 | `generate_module_insights` | Insights del reporte (memo) | C, `_report_data_state` |
| 2138 | `build_individual_report_payload` | Payload del PDF individual (memo) | C |
| 2158 | `athlete_today_tiles` | "Tus números hoy" (memo) | C |
| 2180 | `init_state` | Defaults de sesión | SS (se queda en Streamlit) |
| 2254 | `_known_athlete_names_from` | Registro de atletas ∪ nombres en datos | IO (registro) |
| 2259 | `known_athlete_names` | idem, memo por sesión | SS, IO, C |
| 2277 | `_current_state_snapshot` | Los 10 DataFrames de sesión en un dict | SS |
| 2292 | `_current_report_state_snapshot` | Snapshot + ACWR, monotonía, semanales (+ extras de historia) | SS, PS |
| 2490 | `_athlete_report_payload` | Payload del PDF atleta para Resumen y Fuerza | PS, C |
| 2498 | `_athlete_eval_source` | Fuente de evaluación elegida | SS |
| 2507 | `_athlete_payload_jump_df` | Evaluaciones de esa fuente | SS |
| 2555 | `_current_report_debug_info` | Datos del panel de diagnóstico | SS, PS |
| 2649 | `_active_dataset_rows` | Resumen de datasets cargados | IO, SS |
| 2760 | `_full_history_weekly_load` | Carga semanal con historia completa | PS |
| 2785 | `_overview_current_week_slice` | Semana actual de una tabla semanal | R (acepta `today=`) |
| 2835 | `_load_readouts_for` | Lectura de carga del PDF por atleta (memo; CLAUDE.md) | SS, C |
| 2848 | `_load_readout_for` | Lectura de un atleta | vía `_load_readouts_for` |
| 2876 | `_acwr_reading_for` | ACWR por el gate único `professional_acwr_reading` | SS (snapshot) |
| 2992 | `_overview_missing_srpe_count` | Atletas con sesiones sin sRPE en la semana | R (acepta `today=`) |
| 3023 | `_overview_raw_history` | Raw con historia completa si está en sesión | SS |
| 3032 | `_overview_raw_sessions` | Sesiones completadas según Raw | R (acepta `today=`) |
| 3068 | `_overview_completion_snapshot` | Tarjeta "Adherencia" (envuelta con caché en 3181) | R, `metrics` |
| 3205 | `_push_notice` | Cola de avisos | SS (Streamlit) |
| 3244 | `_sync_processed_upload_state` | Qué archivos subidos ya se procesaron | SS (Streamlit) |
| 3261 | `_processed_file_status` | idem | SS (Streamlit) |
| 3269 | `_mark_file_as_processed` | idem | SS (Streamlit) |
| 3287 | `_run_questionnaire_raw_job` | Parsea cuestionario crudo, guarda local y remoto | SS, IO |
| 3370 | `rebuild_load_state` | Fuerza recálculo de carga | PS |
| 3374 | `ensure_local_store_hydrated` | Hidrata sesión desde el store | SS, IO, PS |
| 3395 | `hydrate_local_store` | alias | idem |
| 3399 | `hydrate_remote_datasets` | Baja datasets de Supabase al store local | SS, IO |
| 3437 | `hydrate_evaluations_from_store` | idem para evaluaciones | SS, IO, PS |
| 3485 | `_data_loaded` | Si hay algún dataset | SS |
| 3498 | `_run_dataset_job` | Parsea un archivo, fusiona, guarda local y remoto | SS, IO |
| 3562 | `_pending_upload_rows` | Filas de la tabla de pendientes | SS |
| 3615 | `_save_profile_from_evaluation` | Guarda sexo/deporte/nivel desde la carga | SS, IO |
| 3685 | `_evaluation_record_signature` | Identidad de un test en la cola | `normalize_athlete_name` (IO solo de nombre) |
| 3705 | `_evaluation_day_signature` | Identidad atleta+día | idem |
| 3710 | `_pending_evaluation_impact` | Si un pendiente actualiza o duplica historial | idem |
| 3748 | `_pending_evaluation_rows` | Tabla de pendientes | idem |
| 3769 | `_pending_evaluation_group_rows` | Pendientes agrupados por atleta y día | idem |
| 5203 | `_decision_week_context` | Datos semanales de Hoy filtrados por contexto | SS, PS |
| 5877 | `_hoy_panel_payload` | Payload del panel navy de Hoy | SS |
| 7138 | `_athlete_options` | Unión de atletas | vía `known_athlete_names` |
| 7166 | `_athlete_days_since_evaluation` | Días desde la última evaluación | R, SS |
| 7252 | `_team_latest_evaluations` | Última evaluación por atleta (memo de sesión) | SS, PS |

Las 7 marcadas "(Streamlit)" o `init_state` son gestión de la sesión de
Streamlit: no tienen equivalente en el servicio y se quedan.
Las de `_evaluation_*` no tocan el store: las clasifico (b) solo porque
importan `normalize_athlete_name` desde `local_store`; en la práctica se mueven
como (a).

### 2.3 (c) Pantalla (se queda en Streamlit)

48 funciones, ~2.760 líneas. Las grandes: `render_decision_panel` (486),
`_render_evaluation_body` (359), `_render_athlete_load_tab` (278),
`_render_hoy_signals` (188), `_render_athlete_summary_tab` (187),
`_render_team_rankings_tab` (145), `_render_team_load_history` (101). Varias
**mezclan cálculo dentro del render** (p. ej. `_render_hoy_signals` arma
alertas y calidad de datos; `render_decision_panel` calcula bloques). La regla
del plan: se extrae el cálculo a una función del motor y el render la llama,
**dejando la llamada con el mismo nombre en app.py** (los tests estáticos
buscan esas cadenas; ver §5).

Lista completa: `_alert`, `render_brand_bar`, `render_module_header`,
`render_subsection_header`, `render_status_badges`, `render_quality_alert_chip`,
`render_evaluation_source_selector`, `render_product_alert_feed`,
`render_sidebar_status_panel`, `render_report_note`, `render_jump_flag_chips`,
`render_jump_feedback`, `render_force_time_interpretation`,
`render_force_time_detail_block`, `render_jump_temporal_delta_table`,
`render_jump_baseline_delta_table`, `_render_strength_quadrant_section`,
`_render_athlete_visual_blocks`, `_render_estimated_strength`,
`_render_athlete_achievements`, `_render_performance_debug_panel`,
`_readout_metric`, `_render_hoy_load_table`, `_render_registration_kpi`,
`render_overview_cards`, `_flush_notices`, `_render_development_profile_counts`,
`_decision_pending_evaluations`, `render_decision_panel`, `_render_hoy_alert_panel`,
`_render_hoy_signals`, `_render_hoy_sources`, `_render_hoy_view`,
`_render_athlete_load_tab`, `_render_team_load_history`, `_render_evaluation_body`,
`_render_no_plataforma_view`, `_render_athlete_summary_tab`,
`_render_athlete_strength_tab`, `_render_athlete_journey_tab`,
`_render_athlete_title`, `_render_athlete_numbers_block`, `_render_atleta_view`,
`_render_team_map_tab`, `_render_team_load_tab`, `_render_team_study_ranking`,
`_render_team_rankings_tab`, `_render_equipo_view`.

### 2.4 Código muerto (40 funciones, ~710 líneas)

26 funciones se definen arriba y **se reemplazan más abajo** por la versión de
`modules/` (líneas 1.180–1.185 y 2.015–2.081): `parse_xlsx_questionnaire`,
`parse_completion_report`, `parse_rep_load_report`, `parse_forceplate_file`,
`parse_jump_eval`, `parse_raw_workouts`, `parse_maxes_health`, `calc_dri`,
`calc_zscores`, `calc_eur`, `calc_nm_profile`, `_prepare_jump_df`,
`_records_to_jump_df`, `_dataset_df_to_remote_records`, `save_remote_dataset`,
`load_remote_dataset`, `_jump_df_to_db_records`, `save_evaluation`,
`load_evaluations`, `chart_acwr`, `chart_monotony_strain`, `chart_wellness`,
`chart_volume_by_tag`, `chart_completion`, `chart_cmj_trend`, `export_excel`.
Más 6 sin ninguna referencia (`_normalize_eur_series_to_ratio`,
`_calc_eur_from_records`, `_metric_delta`, `_format_monotony_display`,
`_format_strain_display`, `render_overview_card`) y 8 helpers que solo usan las
muertas (`_read_csv_with_fallback`, `_read_forceplate_xlsx`, `_extract_best`,
`_read_xlsx_rows`, `_wellness_score`, `_dataset_event_date`,
`_dataset_row_signature`, `_json_safe_value`).

No se mueven: se borran (PR 5). Es seguro para los números porque nunca se
ejecutan, pero hay que verificar que ningún test estático busque una cadena que
solo vive ahí.

### 2.5 Lógica fuera de funciones

- **Barra lateral (3.811–4.922, ~1.110 líneas):** alta/edición de perfiles
  (validación y fusión del registro de perfiles), carga de evaluaciones de
  plataforma (validación de fecha, peso corporal, altura de caída DJ), cola de
  pendientes, guardado local y en Supabase, backfill histórico de DJ.
- **Vista Reportes (7.609–7.949, ~350 líneas):** firma de la vista previa,
  armado del payload de exportación (Excel + PDF) y su caché en sesión.

Es lógica real mezclada con widgets. Va al final del plan (PR 12) y con cuidado:
varios tests estáticos fijan cadenas de este bloque (`key="eval_dj_drop_height_choice"`,
`record["DJ_drop_height_cm"] = manual_dj_drop_height_cm`, textos del backfill).

---

## 3. Los tres puntos difíciles

### 3.1 El caché (`derived_cache`)

**Cómo funciona hoy.** `cached_call(name, fn, *args, **kwargs)` arma una firma
con: (1) el contenido de cada argumento (hash por bloques de dtype para
DataFrames, recursivo en dicts/listas; si algo no se puede firmar, se ejecuta sin
caché); (2) `_store_version()`: mtime y tamaño de cada archivo de
`local_store.STORE_DIR`; (3) `_app_day()`: `app_today()`. Guarda en
`st.session_state["_derived_cache"]` un `OrderedDict` LRU de 256 entradas, TTL
de 1.800 s, y devuelve copias profundas. Si no hay contexto de Streamlit, no
cachea.

**Propuesta: separar firma, almacenamiento y proveedores, sin tocar la firma.**

1. **La firma no cambia.** `build_signature`, `_fingerprint`,
   `_frame_content_hash` quedan idénticos. Un test nuevo fija la firma de
   entradas conocidas (golden) antes de tocar nada.
2. **Almacenamiento por protocolo.** `CacheBackend` con `get(sig)`,
   `put(sig, value)`, `clear()`, `bump(stat)`. Dos implementaciones:
   - `SessionStateBackend`: exactamente lo de hoy (mismo `OrderedDict`, mismas
     claves `_derived_cache` y `_derived_cache_stats`, mismo TTL y tamaño).
   - `MemoryLRUBackend`: el mismo LRU en memoria del proceso, con `threading.Lock`
     para el servicio. Tamaño configurable (con DataFrames de 82k filas, 256
     copias profundas pueden no entrar en la memoria de una función serverless).
3. **Resolución del backend.** `derived_cache.set_backend_resolver(fn)`. Por
   defecto el resolver hace lo de hoy: si hay contexto de Streamlit devuelve
   `SessionStateBackend`, si no, `None` (sin caché). El servicio registra su
   `MemoryLRUBackend` al arrancar. Streamlit no cambia de comportamiento porque
   el default es el actual.
4. **Proveedores de versión y día, inyectables.**
   - Día: `_app_day()` sigue leyendo `app_today()`; como el reloj pasa a ser
     inyectable por contexto (§3.3), la firma usa el mismo día que el cálculo.
   - Versión del store: `set_store_version_provider(fn)`. Default: el mtime/tamaño
     de hoy. Para un servicio que lee Supabase, un proveedor que lea
     `max(updated_at)` y `count` de `dataset_rows` y `evaluations` (las dos tablas
     ya tienen `updated_at` con trigger). Limitación honesta: un borrado no mueve
     `max(updated_at)` y el `count` solo lo detecta si no se compensa con un alta.
     La solución sólida es una tabla `data_version` con trigger, pero eso es fase
     de base de datos, no fase 0. Mientras tanto el TTL de 30 min sigue como red.
5. **Nunca por identidad de objeto:** se mantiene. El backend nunca ve el
   objeto, solo la firma.

Otros cachés ocultos que el servicio tiene que conocer (no se tocan en fase 0):
`athlete_load_readout` escribe `__professional_jump_history_cache__<atleta>` en
el dict de estado que recibe (por eso `_shared_load_readouts` pasa
`dict(state)`); `page_state` guarda firmas de reconstrucción en la sesión;
`lru_cache` en `athlete_names` y `app_version`.

### 3.2 El acceso a datos (`remote_store` / `local_store`)

**Hoy.** `remote_store._get_secret_or_env(name)` mira `st.secrets[name]` y si no
está, `os.getenv(name)`. Claves: `SUPABASE_URL` / `THRESHOLD_SUPABASE_URL`,
`SUPABASE_SERVICE_ROLE_KEY` / `SUPABASE_KEY` / `THRESHOLD_SUPABASE_KEY`,
`SUPABASE_DATASETS_TABLE`, `SUPABASE_EVALUATIONS_TABLE`. HTTP por REST con
`requests`. `local_store` resuelve `THRESHOLD_STORE_DIR` al importarse.

**Propuesta.**

1. `threshold_engine/config.py` con `EngineConfig` (dataclass inmutable:
   `supabase_url`, `supabase_key`, `datasets_table`, `evaluations_table`,
   `store_dir`) y `EngineConfig.from_env()` que respeta los mismos nombres y la
   misma precedencia de alias que hoy.
2. `remote_store` deja de importar Streamlit. `_get_secret_or_env` consulta un
   **proveedor de secretos** registrable (`set_secret_provider(fn)`); el default
   es `os.getenv`. app.py registra, al arrancar, un proveedor que mira
   `st.secrets` primero y después el entorno: **misma precedencia que hoy**.
3. El servicio no registra nada: lee variables de entorno. La `service_role` key
   vive solo en el servidor; nunca viaja a React.
4. `local_store` no cambia en fase 0 (la variable de entorno alcanza). Pasar
   `store_dir` por parámetro en todas sus funciones es mucho cambio para nada
   mientras haya un solo store.
5. Efecto colateral buscado: desaparece el riesgo R5 (los `try: from
   modules.remote_store import … except Exception` de `myjump`, `plyo_catalog` y
   `strength_quadrant` que, sin Streamlit, se tragan el `ImportError` y devuelven
   datos incompletos sin avisar).

### 3.3 El reloj (`app_today` / `app_now`)

**Hoy.** Ya está centralizado: `app_clock._utc_now()` es el único lector del
reloj del sistema y un test (`test_no_raw_clock_calls_outside_app_clock`) lo
vigila en `modules/`, `charts/`, `pages/`, `scripts/`, `app.py` y
`local_store.py`. `frozen_app_now()` congela la hora con una **variable global**
(no es seguro con varios hilos).

**Propuesta.**

1. `_frozen_utc` pasa de global a `contextvars.ContextVar`. `frozen_app_now()`
   mantiene su API y su comportamiento en un solo hilo (los tests actuales no
   cambian). En el servicio, cada request puede fijar su "ahora" (por ejemplo un
   `as_of` para reproducir un reporte) sin afectar a otro request.
2. En la frontera pública del motor, las funciones reciben `today` explícito.
   Las que hoy tienen `today=None` adentro (`_overview_current_week_slice`,
   `_overview_raw_sessions`, `_overview_completion_snapshot`,
   `_overview_missing_srpe_count`) se mueven tal cual: el default sigue siendo
   `app_today()`, así Streamlit no cambia.
3. La firma del caché lee el día del mismo `ContextVar`: un request con `as_of`
   no comparte entradas con otro día.
4. Un test nuevo extiende la regla "nadie lee el reloj fuera de `app_clock`" a
   `threshold_engine/` (el test actual no mira esa carpeta y no se modifica).
5. Advertencia: los hilos nuevos no heredan el `ContextVar` en Python 3.13. Hoy
   solo el render de kaleido corre en un hilo, y no lee el reloj. Lo dejo
   anotado como regla: nada que corra en un hilo propio lee `app_now()`.

---

## 4. Estructura del paquete

### Decisión que condiciona todo: no mover `modules/` en fase 0

Mover `modules/*.py` dentro de un paquete nuevo con archivos-puente rompe tests
existentes, y la regla es no modificarlos:

- 5 tests leen archivos por ruta (`modules/evaluation_rules.py`,
  `report_force_time.py`, `force_time_analysis.py`, `hoy_component.py`,
  `journey_component.py`) y buscan su texto.
- `test_app_clock` recorre `modules/*.py` y `charts/*.py` por carpeta.
- ~90 `mock.patch.object(...)` sobre módulos (`page_state` 33,
  `report_generator` 20, `remote_store` 12, `derived_cache` 7…). Un puente que
  reexporta nombres haría que el parche caiga en el puente y no en el código
  real: el test podría pasar sin probar nada. Se puede evitar con alias en
  `sys.modules`, pero no salva los tests que leen archivos por ruta.

Por eso propongo:

```
Threshold_App/
├── threshold_engine/          # NUEVO. Nunca importa streamlit.
│   ├── __init__.py
│   ├── clock.py               # reexporta app_clock (+ ContextVar)
│   ├── config.py              # EngineConfig.from_env()
│   ├── cache.py               # CacheBackend, MemoryLRUBackend, resolvers
│   ├── state.py               # EngineState: los DataFrames + acwr/mono/semanales
│   ├── load_state.py          # build_load_state(...) extraído de page_state
│   ├── evaluations.py         # cola de evaluaciones manuales (app.py 3635-3809)
│   ├── ingest.py              # jobs de carga sin sesión (parse + merge + persist)
│   └── views/
│       ├── hoy.py             # _overview_*, _decision_*, _hoy_panel_payload
│       ├── atleta.py          # tiles, readouts, días desde evaluación
│       └── equipo.py          # completion, perfiles, últimas evaluaciones
├── modules/                   # se queda; es parte del motor salvo la lista "Pantalla"
├── charts/                    # se queda; parte del motor (PDF)
├── local_store.py             # se queda; parte del motor
└── app.py                     # Streamlit: pantalla + adaptadores de sesión
```

**Cómo lo importa Streamlit:** app.py importa por nombre, conservando los
nombres actuales, por ejemplo
`from threshold_engine.views.hoy import _overview_completion_snapshot`. Las
llamadas en app.py quedan textualmente iguales (los tests estáticos buscan
`_overview_completion_snapshot(`, `build_weekly_summaries(`,
`compute_data_quality_report(`, y uno revisa por AST qué nombres llama
`_render_athlete_summary_tab`, así que nada de `engine.funcion(...)`).

**Frontera del motor** (lo que el servicio puede importar): `threshold_engine`,
`charts`, `local_store` y los módulos de `modules/` marcados Lógica o
Lógica + E/S en §1.1. Un test nuevo lo garantiza: importa todo eso en un
subproceso con `sys.modules["streamlit"] = None` y falla si algo pide Streamlit.

Mover físicamente `modules/` a `threshold_engine/` queda para la fase 1, y solo
con tu aprobación explícita para migrar esos tests.

---

## 5. Plan en PRs

Cada PR: en borrador, un bloque acotado, Streamlit funcionando, verificación de
§5.1. Orden: primero redes, después lo puro, al final lo que toca la sesión.

| # | PR | Qué mueve / cambia | Riesgo |
|---:|---|---|---|
| 1 | **Redes de seguridad** (el primero) | Solo agrega: test de importación sin Streamlit (estado actual: los 35 de `modules/`, los 6 de `charts/` y `local_store`), golden de `build_signature`, guardia de reloj para `threshold_engine/`, `scripts/fingerprint_scenarios.py` (escenarios 50%/100% de cobertura) y extensión de la huella a imágenes del PDF y celdas del Excel (§6, R1-R2). Esqueleto vacío de `threshold_engine/`. | Nulo: no toca código de la app. |
| 2 | Reloj | `ContextVar` en `app_clock`; `threshold_engine/clock.py`. | Bajo. |
| 3 | Config y datos | `remote_store` sin Streamlit, proveedor de secretos, `EngineConfig`. app.py registra el proveedor `st.secrets`. | Bajo-medio: precedencia de secretos. |
| 4 | Caché | Backends y resolvers de `derived_cache`; firma intacta (golden). | Medio: cambiar aciertos del caché no cambia números pero sí tiempos. |
| 5 | Borrar código muerto de app.py | 40 funciones, ~710 líneas. | Bajo; chequear cadenas de tests estáticos. |
| 6 | (a) puras de app.py | Las 24 (a) no-UI → `views/hoy|atleta|equipo`. | Bajo. |
| 7 | (b) que solo necesitan `today` | `_overview_current_week_slice`, `_overview_raw_sessions`, `_overview_completion_snapshot` (y su envoltura con caché en el mismo lugar), `_overview_missing_srpe_count`, `_athlete_days_since_evaluation` (recibe `jump_df`). | Medio: fronteras de semana a medianoche. |
| 8 | Cola de evaluaciones | `_build_manual_evaluation_record`, `_evaluation_*`, `_pending_evaluation_*` → `evaluations.py`. | Bajo. |
| 9 | Estado explícito para reportes | `EngineState` + `generate_module_insights`, `build_individual_report_payload`, `athlete_today_tiles`, `_load_readouts_for` (cacheado igual, CLAUDE.md), `_acwr_reading_for` (gate único), `known_athlete_names`. app.py arma el estado desde la sesión. | Medio-alto: copias del dict (R4). |
| 10 | Estado de carga | `build_load_state(...)` sale de `page_state.ensure_load_state`; `page_state` queda como contabilidad de sesión. | Alto: ACWR/monotonía sobre historia completa. |
| 11 | Hoy y Equipo con estado | `_decision_week_context`, `_hoy_panel_payload`, `_team_latest_evaluations`, `_development_profile_counts`; cálculo embebido en `_render_hoy_signals` y `render_decision_panel`. | Alto. |
| 12 | Ingesta y barra lateral | Lógica de `_run_dataset_job`, `_run_questionnaire_raw_job`, `hydrate_*`, perfiles y guardado de evaluaciones → `ingest.py`; la sesión y los avisos se quedan. Las cadenas fijadas por tests se quedan en app.py. | Alto: escribe datos. |

**Reglas de avance (aprobadas el 18/12/2026):**
- **Un PR por vez.** Al terminar cada PR se frena y se avisa; el siguiente no
  arranca hasta que el anterior esté revisado y mergeado.
- **Punto de decisión después del PR 9:** se frena y se avisa antes de
  arrancar los PR 10-12 (los de mayor riesgo).

**Total estimado: 12 PRs** después de este documento (11 si se omite el 5).
**El primero es el PR 1**: no mueve nada y es el que hace confiables los otros once.
Los PR 2–4 se pueden revisar en cualquier orden entre sí; del 6 en adelante,
en orden.

### 5.1 Verificación en cada PR

1. **pytest completo** con un store temporal:
   `THRESHOLD_STORE_DIR=$(mktemp -d) python -m pytest -q`. Mismo número de
   passed que la línea base + los tests nuevos, exit 0. **Línea base medida el
   18/12/2026 sobre `1a69577`: 1256 passed, 1 skipped, 1115 subtests passed,
   exit 0, 31 min 43 s** (4 CPU, serie).
2. **Ningún test existente modificado**:
   `git diff --diff-filter=MD --name-only origin/main -- tests/` vacío (solo
   altas de archivos nuevos).
3. **Huella idéntica byte a byte**, dos escenarios, en el mismo entorno (mismo
   Chromium) antes y después:
   - Sembrar con `seed_store` de `scripts/benchmark_views.py` en un
     `THRESHOLD_STORE_DIR` temporal (`flight_times=True`,
     `teambuildr_lift_names=True`).
   - Escenario **100%**: el store sembrado tal cual (cada día con series en Raw
     tiene sRPE).
   - Escenario **50%**: el mismo store sin el sRPE de un día de entrenamiento de
     cada dos, por atleta, de forma determinista (lo hace
     `scripts/fingerprint_scenarios.py`, PR 1).
   - Cada corrida usa una **copia fresca** del store (la app escribe en él).
   - `python scripts/output_fingerprint.py "<fecha-hora fija>" before.json` en
     `main` y `after.json` en la rama; `diff before.json after.json` vacío.
   - Desde el PR 1 la huella incluye figuras del PDF (JSON), valores del Excel,
     No-Plataforma, el PDF de equipo ("Todos", profe), el PDF de cliente de los
     mismos 3 atletas, el Excel de equipo y el estado de kaleido. La huella de `main` se regenera con el
     script nuevo en el mismo entorno, y el estado de kaleido se registra en las dos.
4. **Benchmark** (criterio del 18/12/2026, reemplaza al anterior):
   `scripts/benchmark_views.py`, 3 rondas intercaladas (main, rama, main, rama,
   main, rama). Se comparan las **medianas** por vista. Hay regresión solo si la
   mediana de la rama supera **a la vez** `mediana_main × 1,10` **y**
   `mediana_main + 0,3 s`. Los PRs que no cambian código que ejecuta la app
   (docs, tests, scripts) no corren benchmark.
5. **Importación sin Streamlit** (desde el PR 1): el test nuevo en verde, con la
   lista ampliada en cada PR que suma módulos al motor.

---

## 6. Riesgos: qué podría cambiar un número sin que un test lo detecte

| # | Riesgo | Por qué hoy no se detecta | Cobertura |
|---|---|---|---|
| R1 | **Imágenes del PDF.** Un gráfico del PDF cambia y el texto no. | La huella guarda el texto del PDF y un hash de los specs plotly del dashboard, pero no las figuras del PDF. | PR 1: la huella captura el JSON de cada figura que va a `_plotly_figure_to_png_bytes` (antes del render, así no depende de Chromium) y lo hashea. |
| R2 | **Excel.** | La huella no genera el Excel. | PR 1: agregar hash de valores de cada hoja (`openpyxl`, sin estilos). |
| R3 | **Kaleido vs gráfico de respaldo.** Sin Chromium el PDF sale con gráficos de reportlab, con otro texto. | Dos entornos distintos dan huellas distintas sin cambio de código. | Antes y después en el mismo entorno; la huella registra si kaleido estaba activo (`kaleido_disabled_reason()`), y si difiere, la comparación no vale. |
| R4 | **Copias y mutación del estado.** `athlete_load_readout` escribe un caché dentro del dict que recibe; el caché derivado devuelve copias profundas. Mover código puede pasar a compartir un dict que antes era copia. | Los números iguales en un atleta pueden diferir en el segundo por el caché interno. | Copiar textualmente los `dict(state)`; test nuevo: el estado de entrada queda igual después de cada función del motor; la huella recorre 3 atletas seguidos (detecta contaminación entre atletas). |
| R5 | **`ImportError` tragado.** `myjump`, `plyo_catalog`, `strength_quadrant` hacen `try: from modules.remote_store import … except Exception`. Sin Streamlit, devuelven datos locales solos, sin aviso. | En Streamlit siempre está instalado. | PR 1 (test de importación sin Streamlit, incluido `remote_store` una vez arreglado) y PR 3 (`remote_store` sin Streamlit). |
| R6 | **Momento de evaluar `today`.** Mover un `today=None → app_today()` puede cambiar en qué momento se lee el reloj cerca de medianoche, o con qué día firma el caché. | Los tests congelan la hora; no prueban el cruce. | Tests nuevos con `frozen_app_now` a las 23:59:59 y 00:00:00 de un lunes, comparando dashboard y readout. |
| R7 | **Tres normalizadores semanales casi iguales** (`_overview_weekly_frame`, `_normalize_weekly_frame`, `_decision_normalize_weekly_frame`; difieren en `None` y en `is_current_week`). | Unificarlos "porque son lo mismo" cambiaría filas en bordes. | Regla de fase 0: se mueven los tres tal cual; unificar es otro PR, con su propia huella. |
| R8 | **Firma del caché.** Un cambio en `_fingerprint` cambia aciertos, no números, pero puede servir un resultado viejo si deja de incluir algo. | Ningún test fija la firma. | Golden de `build_signature` (PR 1). |
| R9 | **Estado global de `report_generator`** (`LAST_PROFESSIONAL_INDEX`, `_kaleido_state`). Dos PDF a la vez en un servicio se pisan. | Streamlit genera uno por sesión. | No cambia en fase 0; queda como requisito del servicio (un PDF por proceso o un lock). |
| R10 | **Cobertura de la huella.** Recorre 3 atletas, Hoy, Atleta, Equipo y Reportes en el store local. No recorre Supabase ni No-Plataforma (MyJump) ni el PDF de equipo. | — | Para PR 3 y 12: los tests de `remote_store` con `_supabase_request` simulado (ya existen en `test_phase3_remote_store.py`) más casos nuevos de precedencia de secretos. Propongo sumar No-Plataforma al recorrido en el PR 1. |

---

## 7. Dependencias pesadas para el servicio

Medido instalando con los mismos pins de `requirements.txt` en un entorno
limpio (Python 3.13, Linux x86_64), solo lo que necesita el motor (sin
Streamlit): `pandas numpy reportlab plotly kaleido openpyxl pypdf pillow requests`.

| Paquete | MB instalado |
|---|---:|
| pandas | 45 |
| plotly | 42 (23 son `graph_objs`) |
| numpy + numpy.libs | 30 + 27 |
| pillow + pillow.libs | 6 + 15 |
| reportlab | 6 |
| openpyxl, pypdf | 2 + 2 |
| kaleido + choreographer | ~1 + ~1 |
| **Total motor (site-packages)** | **~190 MB** (zip -9: **49 MB**) |
| Streamlit y lo que arrastra (pyarrow 163, pydeck 23, streamlit 35, altair…) | ~280 MB más; el servicio no lo necesita |
| Chromium headless shell (lo que usa kaleido) | **283 MB** instalado, ~115 MB comprimido |
| Chromium completo (Playwright) | 392 MB |

Importar `modules.report_generator` (con todo su árbol) tarda ~0,43 s en frío.

**¿El PDF con gráficos corre en serverless?** Kaleido 1.x ya no trae
navegador: necesita un Chrome/Chromium instalado, y la app ya lo configura con
`BROWSER_PATH` o `/usr/bin/chromium`. Si falla, el PDF sale con gráficos de
respaldo de reportlab (no hay generador legacy).

- **Zip serverless (AWS Lambda zip, 250 MB descomprimido; Vercel Python, hoy
  500 MB):** motor 190 MB + headless shell 283 MB = ~470 MB. No entra en Lambda
  zip; en Vercel queda al borde. Además cada render arranca un proceso de
  Chromium: arranque en frío lento y memoria alta. **No lo recomiendo.**
- **Contenedor (Lambda con imagen de hasta 10 GB, Cloud Run, Fly, Railway):**
  entra holgado y es lo que hoy ya hace el CI de gráficos del PDF
  (`pdf-charts-check.yml` instala `chromium`). **Es la opción natural.**
- **Alternativas para no depender de un navegador** (no cambiar nada ahora,
  solo opciones):
  1. Separar el PDF en un worker propio (contenedor con Chromium) y dejar la API
     liviana sin kaleido.
  2. Gráficos del PDF con matplotlib (sin navegador, ~30-40 MB). Implica
     reescribir figuras y **cambia el PDF**: rompe la regla dashboard = PDF a
     nivel visual. No es para la fase 0.
  3. Usar siempre los gráficos de respaldo de reportlab (ya existen). Sin
     navegador, pero son más pobres y hoy son la vía de error.
  4. Renderizar el PDF en el navegador del usuario (React) a partir del JSON de
     plotly: saca Chromium del servidor pero duplica el armado del PDF.

Fuentes de los límites: [Lambda quotas](https://docs.aws.amazon.com/lambda/latest/dg/gettingstarted-limits.html),
[Vercel Python 500 MB](https://vercel.com/changelog/python-vercel-functions-bundle-size-limit-increased-to-500mb),
[Kaleido 1.x necesita Chrome](https://plotly.com/python/static-image-generation-changes/).

---

## 8. Decisiones (respondidas el 18/12/2026)

1. **`modules/` queda donde está en la fase 0.** Aprobado.
2. **Criterio de "no más lento"** (actualizado el 18/12/2026, después del PR 1,
   donde `main` contra sí mismo rompía el criterio anterior en 4 vistas):
   3 rondas intercaladas, medianas por vista; regresión solo si la mediana de la
   rama supera a la vez `mediana_main × 1,10` y `mediana_main + 0,3 s`. Sin
   benchmark en PRs que no cambian código que ejecuta la app (docs, tests,
   scripts). Ver §5.1.
3. **Borrar el código muerto (PR 5):** aprobado. Antes de borrar cada una de las
   26 funciones redefinidas, verificar que ningún código de nivel superior la
   llame **entre su `def` y la reasignación** (app.py corre de arriba hacia
   abajo: en ese tramo la versión "muerta" está viva). La verificación se lista
   por función en el PR.
4. **Extender la huella** (imágenes del PDF por JSON de figura, valores del
   Excel, No-Plataforma): aprobado, en el PR 1. La huella de `main` se regenera
   con el script nuevo, en el mismo entorno, registrando el estado de kaleido en
   ambas.
5. **Punto de decisión después del PR 9** y **un PR por vez** (ver §5).
