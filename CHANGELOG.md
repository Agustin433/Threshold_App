# Changelog

Resumen acumulado del trabajo de estabilizacion y consolidacion hecho hasta este checkpoint.

## 2026-12-11 a 2026-12-18 - PRs #61 a #68

- #61 (11/12): rediseño visual del dashboard (tema Threshold, vistas Hoy y Atleta).
- #62 (16/12): la semana de referencia por defecto es la última cerrada, no la semana en curso.
- #63 (16/12): rendimiento: caché de la lectura de carga por atleta y firmas más baratas, sin cambios de salida.
- #64 (16/12): `CLAUDE.md` con las reglas para agentes.
- #65 (17/12): ACWR solo como contexto: sin zonas, semáforo ni rangos en el PDF y el Excel.
- #66 (17/12): PDF de equipo: las tarjetas muestran solo agregados del equipo, no los del primer atleta.
- #67 (17/12): Excel/PDF: fecha real de la última evaluación (no "Pendiente") y semana de referencia del dashboard en la fila de equipo.
- #68 (18/12): sin generador PDF legacy de respaldo; si reportlab falla, error claro y el Excel sigue disponible.

## 2026-12-09 - PR W: un solo gate de ACWR y un solo perfil en todas las vistas del atleta

1. Gate unico del ACWR: `load_monitoring.acwr_reading` (puro) y
   `report_generator.professional_acwr_reading` (con el pedido de registro).
   El ACWR que se muestra es el del ultimo dia entrenado; vale si la
   cobertura de sRPE de los 28 dias que terminan ESE dia lo habilita (gate
   diario de `calc_acwr`), no la de hoy. Si esta bloqueado no hay numero (no
   se cae a un valor viejo). Fecha anterior a hoy: "ACWR al dd/mm: x.xx".
   Lo leen la pag. 2 del PDF (texto y grafico), el anexo (fila y grafico de
   carga), la hoja ejecutiva, los insights, Recorrido, Atleta > Carga,
   Atleta > Resumen, Hoy (con la semana elegida) y Equipo. El KPI de registro
   (% de RPE en los 28 dias hasta hoy) sigue igual: mide el habito.
2. Pag. 2: la linea de cobertura ya no decide si el ACWR "se muestra"; hay
   una linea "ACWR EWMA: ..." con el mismo texto que la fila del anexo. El
   pedido de registro aparece una vez.
3. Graficos semanales (pag. 2 y anexo): punto = ACWR del ultimo dia
   entrenado de la semana si el gate lo habilita (antes: el ultimo valor
   valido de la semana en la pag. 2 y el domingo de descanso en el anexo).
   Semana bloqueada: sin punto, sin interpolar.
4. Atleta > Resumen: radar, lectura de perfil y ACWR salen de
   `professional_summary_readings` (historial de plataforma preparado con
   `profile_df`). `professional_summary.neuromuscular_profile_view`: la misma
   vista para Resumen y el paso Perfil NM del Recorrido.
5. Perfil con z y sin SJ: "Patrón sin clasificar: falta SJ para calcular el
   EUR" en vez de "Sin patrón definido" (`jump_analysis.unclassified_profile_label`),
   en el PDF (pag. 1) y en el Recorrido.
6. `tests/test_acwr_single_gate.py`: atleta que entreno hasta el 06/11 con
   70% de RPE a esa fecha y 60% a hoy (antes: pag. 2 ocultaba el ACWR y el
   anexo lo mostraba); Lucas sin puntos en las semanas bloqueadas; radar de
   Resumen == tabla de z del PDF == Perfil NM.
7. La lectura de CARGA ya no la decide el semaforo de `data_quality` (que
   ponia rojo con bienestar < 50% de los dias con RPE, pedia 80% de RPE para
   verde y usaba la ventana del reporte). La deciden solo el RPE de 28 dias
   (`rpe_coverage`, >= 70%) y el gate unico del ACWR: "Lectura final" del
   anexo, "Carga:" de las senales del ejecutivo, motivos de confianza y la
   decision sugerida. El bienestar nunca bloquea la carga.
8. `rpe_coverage.registration_by_athlete` / `RegistrationCoverage`: la unica
   fuente del % de RPE y del % de bienestar (sesiones con bienestar ese dia /
   sesiones, 28 d, tope 100%). La usan el ejecutivo ("RPE: 100% de las
   sesiones (28 d, 20/20) · Bienestar: 35% de las sesiones (28 d)", sin
   semaforo), la pag. 2, el anexo, el KPI de Hoy, el Recorrido y la vista
   Datos (`data_quality`, que ya no lo consume ninguna lectura de carga).
9. Anexo sin fila "Zona ACWR" ni "zona" en las senales y la decision del
   profe: el ACWR no tiene zonas (Impellizzeri et al. 2020, IJSPP 15:907).
10. Gate de 7 dias: el motivo dice "falta RPE en la última semana".
11. Sin sesiones en los ultimos 14 dias: "ACWR al dd/mm: x.xx · Sin
    entrenamientos desde dd/mm" en lugar de "carga crónica en formación".
12. `tests/test_load_reading_no_semaphore.py`: RPE 100% + bienestar bajo,
    cuatro casos reales anonimizados, % de bienestar <= 100, anexo sin zona,
    atleta que dejo de entrenar y contrato del % de RPE entre ejecutivo,
    pag. 2, anexo, Hoy y Recorrido.

## 2026-12-09 - PR V: Recorrido con los mismos datos que Resumen y el PDF profe

1. Bug de PR #54: Recorrido leia el `jump_df` de sesion, preparado sin
   `profile_df` (sin cohorte), y Perfil NM decia "sin senal dominante" donde
   el PDF daba z ~ +1.6. Carga mostraba el ACWR sin la cobertura de sRPE de
   PR S.
2. `report_generator.professional_summary_readings(state, athlete)`: una
   sola funcion con las lecturas de las paginas 1 y 2 del PDF profe
   (historial con cohorte, perfil compuesto y tabla de z, carga semanal con
   cobertura, ACWR, bienestar). La usan el PDF y Recorrido; el `state` de
   Recorrido es el de `_athlete_report_payload` (Resumen).
   `professional_acwr_reading`: la fila "ACWR EWMA" del PDF (gate con motivo,
   "ACWR al dd/mm", leyenda de cronica en formacion), compartida.
3. Perfil NM sin referencia: INSUFFICIENT con el motivo del motor de
   referencia (`reference_engine.comparison_group_gap`: "falta sexo en el
   perfil", "grupo de varones con 3 atleta(s) evaluados (minimo 5 para
   percentil, 8 para z)"). El PDF muestra el mismo motivo donde antes no
   decia nada.
4. Carga: nodo ACWR con el pedido de registro (< 70%), el valor con fecha o
   la leyenda de formacion. La linea de cobertura va a Hoy cuando pide algo
   (< 70% o cronica en formacion).
5. `professional_summary`: alertas y lineas de carga con codigo
   (`SummaryItem`); el texto del PDF no cambia. Recorrido elige que va a Hoy
   por codigo.
6. `tests/test_athlete_journey.py`: test de contrato con los frames de
   produccion (saltos y perfiles por `save_dataset`/`read_full_dataset`):
   z, ACWR y cobertura iguales al PDF, contra su texto real. `journey_component.py`
   sin cambios.

## 2026-12-08 - Atleta > Recorrido (grafo por pasos)

1. Pestana nueva "Recorrido" en Atleta (al final; las otras no cambian):
   6 pasos (Atleta, Bienestar, Evaluacion, Perfil NM, Carga, Hoy) con un
   grafo en canvas que crece paso a paso y converge en "Hoy". Se navega con
   la barra de pasos, flechas del teclado o deslizando en el grafo. El paso
   activo vuelve a Python (estado por atleta).
2. `modules/athlete_journey.py`: datos puros, sin calculo propio. Cada paso
   sale de las funciones del resumen profe (`wellness_summary`,
   `weekly_load_summary`, `compute_evaluation_changes`,
   `data_quality_alerts`, `cross_era_banner`, `build_jump_flag_rows`), con
   las mismas fuentes que el PDF profe (historial completo antes que la
   ventana activa). Sin dato: paso INSUFFICIENT con el motivo y nodos sin
   valor, nunca un numero de relleno.
3. `modules/journey_component.py`: Streamlit Custom Components v2 (inline,
   sin build ni dependencias nuevas). Respeta `prefers-reduced-motion`.
4. Tests: `tests/test_athlete_journey.py` (13) y
   `tests/test_journey_component_static.py` (5).

## 2026-11-20 - PR Q: pulido profesional + primera carga

1. Copy de producto (sin cambiar logica): fuera "motor P11", "reporte P2",
   kicker "P11", severidades en ingles (DANGER/WARNING -> Prioridad
   alta/media/baja; categorias en castellano), "readiness" en el sentido de
   calidad de datos (-> "Calidad de datos" / "Estado de los datos"; se deja
   "readiness semanal" donde habla de la preparacion del atleta), "triage",
   insignias en ingles. Encabezado: "Monitoreo de carga, evaluaciones y
   progreso de tus atletas." Subtitulos de las 6 vistas revisados contra su
   contenido real (lista en el PR).
2. Mapa del gimnasio: los rotulos no se pisan. 8 posiciones alrededor del
   punto; los puntos y las lineas del 100% son obstaculos; en zonas densas
   pasa a iniciales y, si no entra, se desplaza con linea guia. El nombre
   completo queda en el hover. En el PDF de atleta/cliente el unico rotulo
   (el propio) nunca se abrevia.
3. Primera carga (benchmark, store de tamano real): ~17-19 s -> ~13-14 s.
   Mismos resultados (tests/test_shared_profile.py):
   - perfil compuesto memoizado por contenido y compartido entre Hoy
     (Perfiles de desarrollo) y Atleta/PDF (`professional_athlete_history`);
   - Hoy prepara el plantel completo y filtra la fuente (reusa la
     preparacion de los insights) y deja el resultado en el memo para Atleta;
   - `normalize_athlete_name` memoizado (funcion pura de la cadena);
   - `calc_monotony_strain`: la serie diaria se prepara una vez por atleta;
   - modelos de carga de los insights: se arman una vez (antes, dos).
4. Sale `docs/pr_p_capturas/` del repo.

## 2026-11-19 - PR P: reestructura de vistas (mover, no reescribir)

De 9 vistas a 6; por defecto "Hoy". Las secciones se mueven sin reescribir
calculos, textos ni graficos (salvo lo de "Se saca" y referencias a nombres
de vistas).

1. Hoy = Overview + Decision: senales y alertas priorizadas (un solo
   selector de fuente; la lectura integrada ya no repite las alertas como
   focos), bloques semanales 1-6 y evaluaciones pendientes, y "Fuentes
   cargadas" al final, colapsado. Sin "Adonde ir despues".
2. Atleta = Profile + Analisis Plataforma + lo individual de Load, con un
   selector de atleta compartido y pestanas Resumen / Evaluacion / Carga y
   bienestar / Fuerza (maximos + fuerza estimada).
3. Equipo = Team + lo grupal de Load: Mapa y cuadrantes (mapa del gimnasio +
   RSI-SJ) / Carga del grupo (estado de carga, resumen semanal del equipo,
   calidad de datos) / Rankings (ultima evaluacion, ranking por z solo con
   cohorte >= 8 del mismo sexo e instrumento, adherencia, maximos del grupo).
4. No-Plataforma, Reportes y Datos (ex Historial): sin cambios.
5. Se saca: Bloque 7 "Ranking de ejecucion registrada"; patrones C y D de
   `_pattern_matches` (los cubre el mapa); cuadrantes CMJ-IMTP secundario y
   DRI-SJ experimental; caption de benchmarks de EUR. "Perfiles de
   desarrollo" cuenta atletas por cuadrante del mapa y por perfil de
   reactividad (A, B, E).
6. Pestanas con estado (`st.tabs(on_change="rerun")`): solo se calcula la
   abierta. Hoy, Atleta, Equipo y No-Plataforma son `st.fragment`.
   `DERIVED_CACHE_TTL_S` 300 -> 1800.

## 2026-11-19 - PR O: velocidad (sin cambiar logica, textos ni que se muestra)

1. `modules/derived_cache.py`: memo por sesion de calculos derivados puros
   (insights, alert feed, calidad de datos, payload individual, nombres de
   atletas, `_prepare_jump_df`, cambios de evaluacion del panel de
   decision). Firma = hash de contenido de cada argumento + mtime/tamano de
   cada archivo del store + dia de la app; TTL 5 min por fuentes remotas.
   Argumento no firmable -> llamada directa. Se invalida tambien
   explicitamente al hidratar, cargar, reemplazar o borrar datos.
2. Overview reutiliza los insights del modulo de reportes mientras los
   datos no cambien (antes ~40-50% de cada rerun).
3. Profile, Team y Analisis son `st.fragment`: un cambio de selector
   re-ejecuta solo la vista.
4. `use_container_width` -> `width` (deprecado).
5. `scripts/benchmark_views.py`: AppTest con datos sinteticos de tamano
   real (82.791 series raw, 12.482 maximos). Overview rerun 10,3 s -> ~0,85 s.

## 2026-11-18 - PR M: correcciones visuales de los PDF

Solo como se ve: mismos datos, secciones, calculos y textos de contenido.

1. "Tu evolucion": 2 graficos por fila (nunca 3), titulos cortos que no se
   cortan ("Fuerza máxima (N/kg)"), eje X con mes y año en español ("nov
   25"), etiquetas de valor con margen. En la serie que mezcla eras (IMTP):
   tramo entre eras punteado, linea vertical "cambio de equipo" y puntos de
   la era anterior huecos con borde marcado. La serie trae `point_eras`
   (solo para dibujar).
2. Mapa del gimnasio (atleta, cliente, profe): impreso, las metas van como
   nota debajo del grafico (antes se cortaban y pisaban "Explosivo - falta
   fuerza"). Puntos de era anterior o de mas de 12 semanas: huecos con borde
   grueso + leyenda corta. La nota del profe dice "Punto hueco".
3. Fuerza estimada: fechas del eje en español ("27 jul").
4. Compaginacion atleta/cliente: ninguna pagina intermedia por debajo del
   60% (antes 40%), se prueban todas las escalas y se elige la de menos
   paginas; piso de escala 0.82 (letra de graficos >= 9 pt). Altos: evolucion
   44 mm por fila, mapa 72, fuerza 52, bienestar 48, posicion en el grupo
   15 + 9 mm por barra. Ignacio atleta: 4 -> 3 paginas.

## 2026-11-17 - PR L: comparar entre eras de plataforma, con aviso

Decision: las evaluaciones de distinta era de plataforma (Valkyria sin
straps / Valkyria con straps / Involution) SI se comparan, en la app y en
todos los PDF, con un cartel que dice que se compara. Plataforma vs
alfombra sigue sin mezclarse; la altura por impulso descartada sigue sin
compararse.

1. `compute_swc_delta` / `compute_evaluation_changes`: IMTP y lo que sale
   de la velocidad integrada se comparan contra la toma anterior aunque sea
   de otra era. Columnas nuevas `Cross_era` y `Comparison_note` ("compara
   Valkyria con straps → Involution con straps: cambió el equipo/protocolo,
   leer como orientativo"; en IMTP agrega "con el protocolo anterior el
   IMTP suele dar ~30% menos"). El umbral max(TE, SWC) sale de la serie de
   la era actual. La fila por tiempo de vuelo acompaña a la altura por
   impulso cuando esta cruza era. Ignacio: IMTP 3235 -> 3491 N (+7.9%),
   mejora relevante con aviso.
2. `compute_baseline_delta`: baseline con las 3 primeras tomas previas
   aunque sean de otra era, con el mismo aviso.
3. Dashboard: cartel (st.warning) arriba de las tablas de cambios y de
   baseline cuando alguna fila cruza era; la senal lleva "⚠ compara ...".
4. PDF profe: tabla del resumen con "(!) cruza era" y cartel bajo la tabla;
   la sintesis de cambios del anexo suma el cartel. Alerta "IMTP con
   protocolo anterior" ahora dice que se compara con aviso.
5. PDF atleta/cliente: "Lo que lograste" celebra la mejora con "(comparado
   con una medición hecha con el equipo anterior / con otro equipo: tomalo
   como orientativo)"; un mismo salto no se celebra dos veces (si hay fila
   por vuelo, no va la de impulso). "Tu evolucion" grafica la IMTP de todas
   las eras con los puntos del equipo anterior huecos y una leyenda.
   La regla de plausibilidad (+25% IMTP, +20% salto) sigue: un salto de
   protocolo grande no se celebra.

Tests: actualizados los que esperaban "no comparable por era".

## 2026-11-17 - PR K: vistas viejas del dashboard sincronizadas con los PDF

1. "Cambio vs baseline" (`compute_baseline_delta`): baseline = primeras 3
   tomas validas ANTERIORES a la actual y de la MISMA era (las alturas por
   tiempo de vuelo cruzan eras y tienen su fila); una altura por impulso
   descartada no entra. Senal con max(TE, SWC) como la tabla de cambios
   (antes DJ +0.15 cm era "mejora"). "no comparable (cruza era)" cuando las
   tomas previas son de otra era; "baseline insuficiente" con menos de 3.
   Ignacio: IMTP +13.5% "mejora vs baseline" -> no comparable (cruza era).
2. "Cambios vs evaluacion anterior" del dashboard usa
   `compute_evaluation_changes` (el del PDF): fila por tiempo de vuelo
   (Ignacio CMJ vuelo 39.8 -> 46.2, +6.4) y marca "verificar" > +20%.
   Tambien las tarjetas de "Perfiles de desarrollo" de Decision.
3. ACWR sin semaforo en el dashboard (Load, Decision, Team, Profile,
   scatter de wellness + carga, alertas): sin bandas Optimo/Precaucion/Alto
   riesgo, sin "Riesgo de carga", "Atletas en zona de riesgo" ni "Zona de
   alerta". El ACWR queda como linea/valor de contexto (Impellizzeri et al.
   2020). Se mantienen las alertas de datos faltantes (ACWR no calculable,
   sesiones sin sRPE) y de monotonia/bienestar. El anexo del PDF profe no
   cambia (`chart_acwr(..., zones=True)`).
4. Adherencia: Overview usa sesiones completadas desde raw en la ventana de
   8 semanas del resumen del PDF profe, sin color de semaforo; el % del
   Completion Report resumido se rotula "periodo del export de TeamBuildr"
   (tambien en Team y en la nota del equipo). Team con un atleta elegido
   muestra sus sesiones por semana (las mismas del resumen del PDF).
   Arreglado: el completion resumido que vuelve del store sin columna Date
   ya no se lee como "sin completion" en el PDF profe.
5. Test de sincronia (AppTest): cambios, baseline, ACWR y adherencia del
   dashboard coinciden con lo que calcula el PDF profe sobre el mismo estado.

Tests: `tests/test_dashboard_pdf_sync.py`, `tests/test_baseline_delta.py`.

## 2026-11-16 - PR J: resumen ejecutivo del PDF profe (2 paginas + indice)

El PDF profe (15-18 paginas) arranca con un resumen de lo que el profe mira
primero; el reporte de siempre queda como anexo, sin cambios de contenido.

1. Pagina 1 "Resumen - Evaluacion": atleta, datos hasta, ultima evaluacion
   (fecha y protocolo/era); cambios vs evaluacion anterior solo con
   variables comparables (marca "supera umbral" si pasa max(TE, SWC);
   "no comparable (cruza era)" entre eras); mapa del gimnasio compacto con
   el atleta resaltado y su cuadrante; radar con la tabla de z (intervalo),
   N y referencia (escalon, era). Linea "Calidad del dato" solo si hay
   alguna alerta: IMTP con protocolo anterior, altura por impulso
   descartada, toma IMTP invalida (curva sin subida), evaluacion de mas de
   12 semanas.
2. Pagina 2 "Resumen - Carga y bienestar": sRPE semanal de 8 semanas con el
   ACWR EWMA como linea de contexto (sin semaforo) y las sesiones
   completadas por semana desde raw (no el % del export); semanas entrenadas
   sin RPE marcadas; bienestar diario con banda personal y la variable que
   mas se movio (en DE); el foco del bloque (el mismo que ve el atleta).
3. Pagina 3: indice con el numero de pagina de cada seccion (dos pasadas de
   maquetado; la primera mide, la segunda imprime).
4. Mismas funciones de datos que atleta/dashboard: `weekly_srpe` y
   `wellness_component_shift` salen de `tolerance_reading` y las usan los dos.
5. Patron D con bateria parcial: "La bateria actual es parcial y la
   interpretacion queda limitada..." una sola vez (lectura fisiologica), no
   repetida en la biomecanica.

Tests: `tests/test_professional_summary.py`.

## 2026-11-16 - PR I: ajustes con reportes reales del 16/11 (Habib, Ignacio)

1. "Tu posicion en el grupo": con cohorte de 5-7 el percentil es el rango
   medio (rango - 0.5)/N x 100, con empates promediados. Percentil y banda se
   acotan a 1-99: nunca 0 ni 100. (Ignacio, ultimo de 6 varones Involution en
   IMTP, decia 0 -> 8.3.)
2. "Tu perfil" (Patron A/B/C/D, "Deficit neuromuscular global", "bateria
   parcial") sale del PDF atleta y cliente; queda solo en el PDF profe (caso
   Habib). Tildes corregidas en las etiquetas de patron y en los textos de
   bateria/interpretacion del profe.
3. Adherencia del Completion Report resumido de TeamBuildr
   (completion_scope "uploaded_period_total", sin fecha): no va como tile en
   atleta/cliente (no tiene ventana conocida; Ignacio 27.9% = 17/61 con 11
   sesiones en 6 semanas; Habib 39.4%). En el PDF profe aparece como
   "Adherencia formal: 27.9% (periodo del export de TeamBuildr)"; antes no
   aparecia.

Tests: `tests/test_real_report_adjustments.py`.

## 2026-11-07 - PR H: coherencia del reporte atleta/cliente (PDFs reales del 06/11)

1. "Foco del proximo bloque" sale del cuadrante del mapa del gimnasio cuando
   el atleta esta ubicado: Base -> fuerza primero; Explosivo - falta fuerza
   -> fuerza maxima; Fuerte - falta explosividad -> potencia, pliometria y
   balistica; Completo -> mantener y transferir. (Anadon, Reinoso y Cornet
   decian "Mantener el bloque actual" estando en Base; Ignacio decia
   "repetir IMTP" estando en "falta fuerza".) Los avisos de IMTP (repetir /
   protocolo anterior) pasan a Proximos pasos. Sin ubicacion en el mapa, la
   logica de siempre. Debajo del mapa queda solo el cuadrante (el "que
   trabajar" es el foco, sin repetirlo).
2. Sin "Tu referencia actual" en "Lo que lograste" (PDF y dashboard):
   duplicaba "Tus numeros hoy" con otro metodo y otra fecha.
3. PDF atleta/cliente con una sola ventana (6 semanas): sin las tablas ni las
   frases de la "ultima semana completa" de carga y bienestar (Florencia
   sueno 6.6 vs 8.0 h; Giffon estres 5.1 vs 6.3). Siguen en el PDF profe.
4. "Tu evolucion": si la ultima toma baja mas que max(TE, SWC) respecto de
   la anterior, frase neutra: "Tu <metrica> bajo entre el <fecha> y el
   <fecha>; la proxima evaluacion nos dice como estas hoy." (Anadon: CMJ por
   vuelo 36.6 -> 32.6 cm).

Tests: `tests/test_report_coherence.py`.

## 2026-11-06 - PR F: mapa Fuerza vs Explosividad del gimnasio (IMTP vs CMJ)

Un mapa del gimnasio con meta: todos apuntan a "Completo". No es una norma
de literatura.

1. Ejes en % de la meta por sexo: X = IMTP relativo bruto (ultima toma), Y =
   CMJ por tiempo de vuelo (ultima valida). Metas por defecto: CMJ varones
   40 cm, mujeres 30 cm; IMTP provisoria = mediana de la ultima toma por
   atleta en la era vigente, por sexo (con los datos reales: varones 48.1
   N/kg con 3 atletas; mujeres sin datos en Involution -> sin definir).
2. Metas editables en Team > "Metas del mapa (solo profe)": cada cambio es
   una fila con fecha (CSV local + Supabase, dataset_rows con dataset_key
   "quadrant_goals"); vale la ultima. Metas vigentes en la leyenda.
3. Cuadrantes con lineas al 100%: Completo / Fuerte - falta explosividad /
   Explosivo - falta fuerza / Base, cada uno con "que trabajar".
4. Color por grupo de edad (<18, 18-29, 30-44, 45+) desde la fecha de
   nacimiento; sin fecha, gris "edad sin cargar".
5. Todos los atletas con sexo, meta, IMTP y CMJ se ubican. Protocolo anterior
   o evaluacion de mas de 12 semanas: relleno claro y "Evaluacion DD/MM/AAAA
   · protocolo anterior"; en dashboard y PDF profe se agrega "con el
   protocolo anterior el IMTP suele dar mas bajo (~30%); posicion
   orientativa". Sin sexo o sin meta: listados aparte.
6. Dashboard (Team) y PDF profe: todos con nombre (rotulo corto + tabla con
   nombre completo). PDF atleta y cliente: "Tu lugar en el mapa del
   gimnasio" con el atleta resaltado y el resto anonimo, su cuadrante y su
   "que trabajar" en una frase.
7. Recorrido: flecha de la ubicacion anterior a la actual; punteada si cruza
   protocolos.

Tests: `tests/test_strength_quadrant.py`.

## 2026-11-06 - PR G: "Como venis aguantando" (bienestar y carga en atleta/cliente)

Problema real: Ignacio De La Vega tiene 42 registros de bienestar y su PDF no
mostraba nada, porque la regla exigia 3 dias en la ULTIMA semana completa.

1. Seccion "Como venis aguantando" en el PDF atleta/cliente y en el dashboard
   del atleta, con la ventana del reporte (6 semanas). Reemplaza las
   secciones "Carga reciente" y "Bienestar": sus frases y su tabla de la
   ultima semana quedan adentro (Giffon conserva lo que tenia).
2. Grafico: bienestar diario con banda personal (media +/- 1 DE de los 28
   dias previos a cada registro, con >= 5 registros previos; se calcula con
   el historial completo) y, si hay sRPE, carga semanal en barras en el eje
   derecho (solo semanas completas dentro de la ventana). Sin sRPE no hay
   barras ni eje.
3. Regla: >= 6 registros en 6 semanas -> grafico completo; 3-5 -> puntos sin
   banda, "pocos registros"; < 3 -> solo el item de Proximos pasos (que
   tambien sigue con 3-5).
4. Frase segun el desvio medio respecto de la banda (+/- 0.5 DE): "Venis
   dentro de tu rango habitual" / "Las ultimas semanas venis por debajo de
   tu rango: cuidemos sueno y recuperacion" / "Venis mejor que tu promedio".
   Si el rango habitual cae en Atencion/Critico se dice. De sueno, estres y
   dolor se destaca solo el que mas se movio (>= 0.5 DE vs su historia).
5. Historial completo de bienestar y sRPE en el estado del reporte
   (`wellness_history_df`, `rpe_history_df`).

Tests: `tests/test_tolerance_report.py`.

## 2026-11-06 - PR E: reporte de atleta con contenido visual

Diagnostico (PDFs reales post #36): Tomas no tenia ningun grafico y su pagina
2 estaba casi vacia; Ignacio solo tenia fuerza estimada.

1. "Tu evolucion" (despues de "Lo que lograste"): una linea por prueba con
   todas las evaluaciones, solo metricas comparables entre eras (CMJ por
   tiempo de vuelo, DJ RSI); IMTP relativa solo con 2+ tomas en la misma
   era. Punto con fecha y valor; banda = primera toma +/- max(TE, SWC). Un
   lugar por evaluacion en el eje X (las tomas cercanas no se pisan). Un
   salto inusual (> +20% / IMTP > +25%) no se grafica. Con 1 evaluacion no
   hay grafico.
2. "Tu posicion en el grupo" reemplaza "Lo que mas se destaca": barras 0-100
   por prueba con referencia (CMJ vuelo, SJ, DJ RSI, IMTP relativo); punto =
   percentil (Phi(z), o posicion entre pares con cohorte de 5-7); banda = el
   intervalo del PDF profe (incertidumbre del SD) pasado a percentil.
   "Comparado con N atletas de Threshold (<escalon>). No es una norma de
   rendimiento." Sin z en el PDF atleta.
3. "Tus numeros hoy": CMJ por vuelo, DJ RSI e IMTP relativa (N/kg) con su
   era ("protocolo anterior" si no es la vigente) y adherencia. Sale el tile
   de IMTP en N y las tarjetas de carga y bienestar de la portada (repetian
   el dato de sus secciones).
4. Compaginacion: el PDF se arma midiendo el llenado de cada pagina; si una
   pagina intermedia queda por debajo del 40%, o la ultima se puede
   absorber, se prueban graficos al 90% y 80% (piso: ~9 pt de fuente) y se
   elige la variante con menos paginas que cumple la regla. Si todo entra
   en una pagina, el PDF tiene una pagina. Bloques chicos (evolucion,
   posicion, fuerza) nunca se separan de su titulo ni de su leyenda.
5. Dashboard del atleta: los mismos tres bloques con las mismas funciones
   (`modules.athlete_report`, `charts.athlete_charts`).
6. Test de paginas de Giffon: rango (1-3) + regla de llenado medida en la
   misma compaginacion, sin depender de las fuentes del entorno.

Tests: `tests/test_athlete_visual_report.py`.

## 2026-11-06 - PR D: ajustes post PR C (radar y textos)

1. Radar: eje "CMJ (vuelo)" (CMJ_ft_cm -> CMJ_ft_Z), misma escalera de
   referencia y una toma por atleta, sin restriccion de era (misma
   plataforma). Reemplaza al CMJ por impulso cuando este no tiene referencia
   (era Involution con < 8 atletas). El perfil compuesto lo usa con el mismo
   criterio, rotulado "CMJ (vuelo)".
2. Menos de 3 ejes con z/percentil: no se dibuja radar. Dashboard: aviso;
   PDF profe: tabla Variable / Valor / Comparacion / Referencia.
3. PDF profe: cada z con intervalo por la incertidumbre del SD de la
   cohorte, SE(SD) ~ SD/sqrt(2(n-1)): "+1.0 (0.8 a 1.3), n=9" (tabla del
   perfil, lectura principal, variable dominante/rezagada). Un decimal: con
   n ~ 10 el segundo decimal es ruido. No incluye la incertidumbre de la media
   ni el error tipico de la medicion.
4. Foco IMTP: "con el protocolo actual" solo si la ultima IMTP es de la era
   vigente (involution_straps); si no, "Tu ultima medicion de IMTP es con el
   protocolo anterior; en la proxima evaluacion tomamos una nueva referencia"
   (Giffon, valkyria_straps 22/05/2026).
5. "Lo que mas se destaca": maximo 2 variables de pruebas distintas (CMJ,
   SJ, DJ, IMTP); DJ RSI, DJ, DRI y tiempo de contacto son la misma prueba.
6. Grafico de fuerza estimada: eje Y "kg" (el rotulo largo vertical pisaba el
   titulo); la ventana va en el titulo. PDF atleta/cliente: encabezado mas
   bajo, graficos mas bajos con leyenda en un renglon, tabla de bienestar en
   pares y diccionario compacto: Giffon pasa de 3 a 2 paginas.

Tests: `tests/test_post_reference_adjustments.py`.

## 2026-11-05 - PR C: referencia de z-scores, radar y eras de medicion

1. Radar y cuadrantes nunca usan la serie propia (INTRA_INDIVIDUAL): esa
   comparacion vive en "Lo que lograste" y en la tabla de cambios.
2. `modules/reference_engine.py`: una toma por atleta (la ultima valida de
   los ultimos 12 meses, por metrica, fuente y era). `cohort_size` cuenta
   atletas; SD entre atletas (ddof=1). Las tomas historicas se puntuan contra
   la referencia de su propia era.
3. `modules/measurement_eras.py`: columna `device` (valkyria_sin_straps
   < 29/01/2026, valkyria_straps 29/01-30/09/2026, involution_straps
   >= 01/10/2026). IMTP y derivados de la velocidad integrada solo se
   comparan dentro de la misma era; alturas por tiempo de vuelo, DJ y fuerzas
   medidas si entre eras. Tabla de cambios profe: "no comparable: cambio de
   software/protocolo". Formulario: dispositivo obligatorio (default
   involution_straps).
4. Grupo de demanda desde Deporte (mapa unico en `athlete_profile.py`):
   intermitentes de equipo, raqueta/combate, resistencia, fuerza-potencia,
   poblacion general. Deportes compuestos: el primero reconocido.
5. Escalera: literatura (deporte + nivel + sexo + instrumento + era) ->
   Deporte+Nivel+Sexo (>= 8) -> Grupo+Sexo (>= 8) -> Sexo (>= 8) ->
   percentil con 5-7 atletas (radar 0-100, nunca mezclado con z) -> < 5 sin
   radar ("todavia no hay grupo de comparacion"). Nunca se mezclan sexos ni
   eras; sin sexo no hay grupo.
6. IMTP en radar/cuadrantes: relativa (N/kg); la absoluta queda descriptiva.
7. Sexo obligatorio al cargar una evaluacion (se guarda en el perfil);
   deporte y nivel opcionales.
8. Literatura: McMahon et al. 2022 (Sensors 22(22):8669,
   doi:10.3390/s22228669), mRSI de rugby: forwards 0.44 +/- 0.08 (n=66),
   backs 0.49 +/- 0.08 (n=55), solo como contexto mientras el nivel no
   coincida. Cada referencia declara `normalizacion`, `eras` y `nivel_uso`
   ("z" o "contexto"); `validate_reference_tables()` lo exige.
9. PDF profe: debajo del radar "Referencia: <escalon>, era <device>, N
   atletas, tomas de <min> a <max>"; lista de atletas en un anexo.
10. PDF atleta/cliente (pendientes de PR B): sin radar; "Tu fuerza" solo con
    grafico de fuerza estimada; sin "Seguir de cerca"; sin ACWR en tabla ni
    diccionario; tablas que no se parten entre paginas.
11. Cita corregida: Comfort et al. 2019, Strength Cond J 41(2):57-79 (no
    J Strength Cond Res).

Consecuencia con los datos reales: la era involution_straps tiene < 8
atletas, asi que SJ, CMJ (impulso) e IMTP salen del radar de quienes ya
midieron con Involution; DJ, DJ RSI y tiempo de contacto se mantienen.

Tests: `tests/test_reference_eras.py`.

## 2026-11-05 - PR B: reportes de atleta y cliente muestran lo que hay

Diagnostico con los PDF reales del 04/11/2026: el PDF atleta no tenia
seccion de comparacion (no era la ventana de 6 semanas: `jump_df` se carga
completo); Giffon tenia IMTP pero sin z ("imtp_reference_missing") y el
texto pedia "Completar IMTP"; portada y seccion de bienestar usaban ventanas
distintas (17.3 vs 13.7); la frase de carga del cliente decia "mas exigente"
con -4.1% semanal.

1. "Lo que lograste" (primera seccion, PDF atleta/cliente y dashboard):
   `compute_evaluation_changes` es el motor unico (tambien de la tabla de
   cambios del PDF profe) sobre todo el historial. Solo mejoras que superan
   max(TE, SWC); CMJ/SJ por tiempo de vuelo si el impulso no es comparable.
   Cambio de altura > +20% entre dos tomas: no se muestra al atleta; el PDF
   profe lo marca "cambio inusualmente grande: verificar tecnica/protocolo"
   (Holgado CMJ 37.5 -> 51.5 cm). Suma mejores marcas nuevas (maxes, solo
   levantamientos principales con registro previo) y sesiones completadas.
   Sin mejoras: "Tu referencia actual: ...".
2. PDF atleta/cliente sin "Sin patron definido", confianza, asimetria IMTP,
   tiempo al pico ni frases meta; el foco aparece una vez.
3. Secciones sin datos evaluables (carga sin sRPE, bienestar < 3 dias) no
   ocupan lugar: pasan a "Proximos pasos" (maximo 2, en positivo).
4. Coherencia: frase de carga con el signo del cambio semanal y referente
   explicito ("las ultimas semanas vienen mas exigentes que tu promedio");
   frase de bienestar segun la clasificacion; un unico valor de bienestar
   (ultima semana completa) con su rango; foco sin metricas que el atleta no
   tiene; sin confianza en atleta/cliente.
5. Portada: "Datos hasta DD/MM/AAAA".
6. Diccionario: solo terminos presentes, junto a "Proximos pasos".
7. Textos de faltante y proximos pasos en `modules/report_messages.py`.
8. Grafico "Fuerza estimada" (Epley, 1-10 reps, levantamientos principales
   con barra en `modules/strength_estimates.py`, mejor valor por dia).
9. `chart_maxes_trend` duplicado eliminado de app.py.

Ajustes de revision (mismo PR):
- IMTP absoluta y relativa > +25% entre dos tomas: solo PDF profe con
  "cambio inusualmente grande: verificar familiarizacion/protocolo"
  (Tomas 2565 -> 3638 N, primer IMTP). En "Lo que lograste", IMTP en una
  linea (N con N/kg entre parentesis).
- "N sesiones completadas" solo con >= 1 por semana en la ventana.
- Fuerza estimada: envolvente movil de 14 dias por ejercicio; sin datos en
  las ultimas 6 semanas el ejercicio no se muestra (y si no queda ninguno,
  tampoco el grafico).
- Carga atleta/cliente: "Mas alta / Similar / Mas baja que tu promedio";
  "Precaucion" por ACWR solo en el PDF profe (Impellizzeri et al. 2020).
- "Seguir de cerca" y "Lo que mas se destaca": maximo 2, por mayor z.
- Secciones del PDF: titulo + primer bloque juntos, el resto fluye.
- PDFs de muestra fuera del repo (datos de salud).

Tests: `tests/test_individual_report.py`.

## 2026-11-04 - PR A2: dependientes de v y serie por tiempo de vuelo

1. Si la altura CMJ/SJ de una toma esta marcada (regla 6b), tambien salen de
   radar, z, cohorte y comparaciones las variables de la misma velocidad
   integrada: velocidad de despegue, impulso relativo, potencia pico, RSI-mod,
   momentum, EUR, duraciones de frenado/concentrica (limite v = 0), RFD de
   esas fases y rigidez de aterrizaje. Se conservan fuerzas medidas, asimetrias,
   tiempo de vuelo y de contraccion, e IMTP.
2. Serie `CMJ_ft_cm` / `SJ_ft_cm` (h = g*t^2/8) para toda toma con vuelo. Solo
   vuelo-vs-vuelo, misma fuente, umbral max(TE, SWC), rotulada "por tiempo de
   vuelo"; no entra a radar, z ni cohorte, no se guarda.
   `compare_flight_time_height` queda para "Lo que lograste".
3. Tabla de cambios: la fila por impulso no se compara contra una toma mas
   vieja si en el medio hay una marcada ("no comparable: altura por impulso
   inconsistente"); el PDF profe agrega debajo la fila por tiempo de vuelo.

Tests: `tests/test_validity_coherence.py`.

## 2026-11-04 - PR A: validez y coherencia de numeros

1. Altura CMJ/SJ por impulso vs tiempo de vuelo (`evaluation_rules`, regla 6b):
   h_vuelo = 9.81 * t^2 / 8. Si |informada - h_vuelo| > max(3 cm, 8% de
   h_vuelo) en una toma de plataforma, la altura queda fuera de radar,
   z-score, cohorte, EUR, momentum y comparaciones. Rotulo: "altura por
   impulso inconsistente con tiempo de vuelo (probable error de peso en la
   fase de pesaje)". La altura por vuelo se muestra solo en el PDF profe,
   rotulada. No se modifica Supabase. Con los datos reales marca 31 alturas
   en 20 tomas (ninguna de oct-2026). Ref: Street et al. 2001; Moir 2008.
2. Umbral de cambio = max(TE, SWC) en todas las variables: el TE del
   instrumento entra siempre, tambien con 3+ mediciones (antes el SJ quedaba
   en 0.6 cm "Hopkins 0.2·SD").
3. Una sola fuente de z en el PDF profe: el perfil compuesto y el radar ya no
   re-preparan el historial del atleta sin cohorte (el z de literatura pisaba
   el de cohorte: CMJ 1.25 vs 1.29, DRI 0.46 vs 0.72 en el mismo PDF).
4. Adherencia: completion_df solo trae totales del periodo sin fecha y el raw
   de TeamBuildr solo series completadas (sin denominador), asi que no hay
   adherencia por ventana: el tile/fila se omite en vez de decir "Todavia no
   registrado".

Tests: `tests/test_validity_coherence.py`.

## 2026-11-04 - Fecha de evaluacion elegida a proposito

9. El selector "Fecha de evaluacion" arranca vacio y es obligatorio. Una fecha
   de mas de 90 dias, de otro anio o futura no entra a la cola sin marcar
   "Confirmo la fecha". Motivo: el archivo de Involution no trae fecha, y con
   "hoy" por defecto entraron IMTP con el anio corrido.

Tests: `tests/test_evaluation_date_rule.py` (regla pura y formulario real con AppTest).

## 2026-11-04 - Tomas duplicadas con fecha distinta y TE sin pares identicos

8. Toma duplicada: al agregar una evaluacion a la cola (y otra vez en
   "Procesar todo"), si el mismo atleta y fuente ya tiene en el historial o en
   la cola una toma en OTRA fecha con >= 3 metricas identicas y >= 50% de las
   comparables, se bloquea: "posible toma duplicada con fecha distinta
   (DD/MM/AAAA)". No cuentan los valores fijos del protocolo (duracion del
   tiron, altura de caida, peso). Calibrado con los datos reales: duplicados
   16/16 contra un maximo de 2/8 en tomas reales (0 falsos positivos en 43).
5. Umbral de cambio: una toma identica a la anterior se descarta antes de
   calcular la SD de Hopkins y el TE intraindividual (TE = 0 no es fisiologico).

Fecha del IMTP de Involution: el parser no lee ninguna fecha del archivo; la
fecha es la del selector "Fecha de evaluacion" de cada carga. Los IMTP con el
anio corrido (Giffon, Lopez Munoz, Anadon) vienen de ahi, no del parseo.

Tests: `tests/test_duplicate_takes.py`.

## 2026-11-04 - Peso de plataforma invalido y peso de una evaluacion cercana

Dos reglas mas en `modules/evaluation_rules.py`, aplicadas en `_prepare_jump_df`:

6. Peso de plataforma invalido: si Involution calculo un CMJ/SJ sin peso valido
   (0, vacio o impulso relativo negativo), se descartan altura por
   impulso-momento, velocidad de despegue, potencia, impulso, RSI, rigidez,
   fases y momentum de esa toma. Fuerzas, tiempo de vuelo, asimetrias, DJ e
   IMTP se conservan. Aviso rojo con el dato descartado y su altura por tiempo
   de vuelo (solo referencia, otro metodo). Tambien avisa al cargar el archivo.
   Solo aplica a tomas de plataforma con cinematica: una carga manual con solo
   la altura no se toca. Casos reales: Gray y Palazzo 07/05, Florencia Romano
   16/05, Lorenzo 28/09.
7. Peso de una evaluacion cercana: sin peso valido, la fuerza relativa del IMTP
   y el momentum usan el peso medido del mismo atleta a <= 14 dias, rotulado
   ("Peso tomado de la evaluacion del dd/mm/aaaa"). Va en `BW_kg_imputed`, que
   nunca se guarda en Supabase, y no rescata lo descartado por la regla 6.

Tests: `tests/test_platform_body_weight.py`.

## 2026-11-01 - Reglas de validez de evaluaciones (toda la app)

Una funcion por regla en `modules/evaluation_rules.py`, aplicada en
`_prepare_jump_df` y en el resumen force-time; dashboard (Overview, Decision,
Analisis Plataforma, Profile, Team), pagina Jump Evaluation, Excel y los tres
PDF la consumen sin parches por pantalla.

1. Calidad IMTP: (Force@50 - pretension) < 50 N o RFD 0-50 < 1000 N/s marca la toma
   "curva sin subida tras el inicio". El exceso de pretension sobre BW es solo
   informativo (PDF profesional). RFD y
   Force@50-250 se anulan en el frame preparado (no se muestran ni entran en
   DSI, z-scores, deltas ni comparaciones); el crudo queda en Supabase.
2. Fuerza relativa IMTP bruta (PF/masa) y neta ((PF-BW)/masa), rotuladas.
3. Peso fuera de 30-200 kg (incluido 0) = vacio: bloquea relativas, se valida
   en la carga y se guarda NULL. Migracion `20261101120000_evaluations_bw_kg_range.sql`.
4. Evaluacion > 12 semanas: "Evaluacion desactualizada (hace N semanas)" y la
   confianza del perfil baja un nivel.
5. Umbral de cambio: < 3 mediciones = max(SWC fijo, TE del instrumento);
   >= 3 = max(0.2*SD Hopkins, TE intraindividual). La fuente se rotula.

Tests: `tests/test_evaluation_rules.py` con los casos reales (Habib, Anadon,
Santiago Gray, Ignacio De La Vega), verificados en dashboard (AppTest), PDF y Excel.

## 2026-04-07 - Consolidacion documental

Se actualizaron o crearon los documentos principales del proyecto para reflejar el estado actual:

- `README.md`
- `RUNBOOK.md`
- `PROJECT_STATUS_CHECKPOINT.md`
- `SMOKE_TEST_CHECKLIST.md`
- `CHANGELOG.md`

Objetivo:

- dejar una fuente clara de verdad sobre operacion, validacion, estado actual, bugs corregidos y proximo paso recomendado

## 2026-04-07 - Fase 3 y bugfix de historial local

### Fase 3A

- se centralizo la base compartida de persistencia remota en `modules/remote_store.py`
- se unificaron configuracion, checks de habilitacion y request helper

### Fase 3B

- se movieron a `modules/remote_store.py` las operaciones remotas concretas mas duplicadas
- `app.py` y `modules/history_manager.py` pasaron a usar la capa compartida

### Fase 3C

- se elimino duplicacion legacy muerta en `modules/history_manager.py`
- se marco explicitamente el legacy remoto que todavia queda en `app.py`

### Bugfix puntual

- se corrigio `Vaciar dataset local` para que un dataset vaciado no se repueble inmediatamente desde `data/store`
- se mejoro el feedback de exito y backup para que sobreviva al rerun

Impacto:

- menos duplicacion activa en persistencia remota
- menos riesgo de drift entre rutas remotas
- historial local mas confiable

## 2026-04-06 / 2026-04-07 - Fase 1 y Fase 2

### Fase 1

- entorno local reproducible con `.venv`
- comando real y estable para correr la app
- eliminacion de la dependencia de `PYTHONPATH` manual

### Fase 2

- backups y confirmaciones previas para acciones destructivas del historial
- estabilidad de exportaciones visuales con `plotly==6.6.0` y `kaleido==1.2.0`
- mensajes claros cuando Supabase no esta configurado y la app queda en modo local

Impacto:

- la app corre de forma mucho mas confiable
- bajo el riesgo operativo de perdida de historial
- bajo el riesgo de confundir persistencia local con sincronizacion remota

## Validaciones registradas

- compilaciones puntuales con `py_compile`
- `tests.test_phase1_reporting`
- `tests.test_phase2_history`
- `tests.test_phase3_remote_store`
- arranque real de Streamlit
- verificacion de exportacion visual

## Deuda pendiente principal

- seguir consolidando la capa remota
- bajar el peso de `app.py`
- bajar el peso de `modules/report_generator.py`
- sumar restauracion guiada de backups desde la UI
- agregar pruebas end-to-end de UI

## Proximo paso recomendado

Continuar con una fase de consolidacion controlada, no de nuevas features:

- cerrar la deuda remota restante en `app.py` y `modules/history_manager.py`
- o, si se prioriza operacion, sumar restauracion guiada de backups en historial

Para mayor detalle por bloque:

- `CHANGELOG_FASE1_FASE2.md`
- `CHANGELOG_FASE3.md`
