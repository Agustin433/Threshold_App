# Threshold App: reglas para agentes

Streamlit + Supabase. Analítica de rendimiento para un gimnasio de S&C, un
club de handball y clientes online. La app es la fuente; el PDF profe y el
PDF atleta tienen que decir lo mismo que el dashboard.

## Reglas que no se negocian
- Dashboard = PDF: el mismo número, del mismo atleta, en la misma fecha.
  tests/test_dashboard_load_contract.py siempre en verde.
- No modificar tests existentes para que pase un cambio. Si un test choca con
  el pedido, frená y explicá el choque antes de tocar nada.
- Nunca datos de atletas reales en el repo (ni CSV, ni PDF, ni capturas).
  Pruebas y capturas solo con seed_store de scripts/benchmark_views.py en un
  THRESHOLD_STORE_DIR temporal.
- Antes de cambiar nada: pytest completo y guardar la línea base. Al
  terminar, la misma suite + los tests nuevos, con exit code 0.
- Un PR de rendimiento o visual no cambia ningún número: comparar con
  scripts/output_fingerprint.py antes y después (diff vacío).
- PR siempre en borrador. No mergear.

## Dónde vive cada regla (no duplicarla en otro lado)
- Semana de referencia (última semana cerrada): modules/week_scope.py.
- Cobertura de RPE: modules/rpe_coverage.py es la única fuente de la medida
  (no recalcularla en otro módulo; no significa fusionar sus funciones).
- ACWR EWMA: un solo gate (professional_acwr_reading); solo contexto, sin
  zonas ni semáforo.
- Lectura de carga del PDF por atleta: athlete_load_readout
  (report_generator), cacheada en app._load_readouts_for.
- Caché de derivados: modules/derived_cache.py. La firma incluye contenido de
  los datos, versión del store y día de la app. Nunca cachear por identidad
  de objeto.
- Tema visual: .streamlit/config.toml + modules/ui_theme.py. El color de
  texto sobre fondos oscuros nunca depende de un data-testid.
- Secretos de Supabase: el motor lee solo el entorno. Todo punto de
  entrada de Streamlit o script que necesite .streamlit/secrets.toml
  llama a register_streamlit_secret_provider() antes de leer
  configuración (modules/streamlit_secrets.py).

## Cómo trabajar
- Medir antes de optimizar (scripts/benchmark_views.py, dos pasadas
  intercaladas).
- Si una decisión no está en este archivo ni en el pedido, preguntá en vez
  de elegir.
