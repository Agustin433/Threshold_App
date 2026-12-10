"""Shared jump evaluation calculations and neuromuscular profiling."""

from __future__ import annotations

import math
import unicodedata
from typing import NamedTuple

import numpy as np
import pandas as pd

from modules.athlete_names import normalize_athlete_name

from modules.athlete_profile import normalize_deporte
from modules.data_loader import _normalize_legacy_imtp_rfd_aliases_frame
from modules.evaluation_sources import (
    DEFAULT_SOURCE,
    SOURCE_ORDER,
    SOURCE_PLATFORM,
    normalize_source,
)
from modules.evaluation_rules import (
    BW_IMPUTED_FROM_COLUMN,
    IMTP_QUALITY_FLAG_COLUMN,
    JUMP_HEIGHT_DETAIL_COLUMN,
    JUMP_HEIGHT_FLAG_COLUMN,
    PLATFORM_BW_DETAIL_COLUMN,
    PLATFORM_BW_FLAG_COLUMN,
    FLIGHT_TIME_HEIGHT_COLUMNS,
    FLIGHT_TIME_LABEL,
    CMJ_MRSI_LABEL,
    CMJ_RSI_VALKYRIA_LABEL,
    add_cmj_mrsi,
    add_flight_time_heights,
    apply_jump_height_consistency,
    apply_platform_body_weight_quality,
    jump_height_consistency_label,
    jump_height_flagged_tests,
    jump_height_tests_for_variable,
    effective_bw_kg_series,
    impute_body_weight,
    imputed_body_weight_label,
    platform_body_weight_label,
    IMTP_REL_GROSS_LABEL,
    IMTP_REL_NET_LABEL,
    apply_imtp_quality,
    calc_imtp_relative_force,
    downgrade_confidence,
    evaluation_staleness,
    imtp_quality_label,
    resolve_change_threshold,
    sanitize_bw_kg_series,
)
from modules.measurement_eras import (
    ERA_CHANGE_NOTE,
    ERA_CHANGE_SIGNAL,
    cross_era_note,
    era_from_date,
    era_series,
    is_era_dependent,
    resolve_era,
)
from modules.reference_engine import ReferenceEngine
from modules.zscore_sources import (
    Z_SOURCES_WITH_NUMERIC_Z,
    ZSource,
)

# Columnas de la tabla de evaluaciones que NO son metricas numericas. Se
# listan explicitamente porque `_prepare_jump_df` convierte a numerico todo lo
# que no este aca, y una columna de texto olvidada se transformaria en NaN
# silenciosamente.
# Marca que el frame ya paso por `_prepare_jump_df`. Preparar cuesta ~500 ms
# con 18 atletas y cada cuadrante lo repetia, porque nada en la ruta de equipo
# declaraba que el trabajo estaba hecho: `Profile_Composed` solo lo pone la foto
# compuesta de un atleta, asi que el cortocircuito de los graficos no disparaba.
JUMP_PREPARED_COLUMN = "Jump_Prepared"

NON_NUMERIC_EVALUATION_COLUMNS = {
    JUMP_PREPARED_COLUMN,
    "Athlete",
    "Date",
    "Source",
    "Device",
    "NM_Profile",
    "EUR_Profile",
    "EUR_based_profile",
    IMTP_QUALITY_FLAG_COLUMN,
    PLATFORM_BW_FLAG_COLUMN,
    PLATFORM_BW_DETAIL_COLUMN,
    JUMP_HEIGHT_FLAG_COLUMN,
    JUMP_HEIGHT_DETAIL_COLUMN,
    BW_IMPUTED_FROM_COLUMN,
}

# Ref1: Normative data EFL 2025 - professional male soccer.
# External z-scores below are orientative, not normative, for other sports.
# Ref2: McMahon et al. 2022 - Super League vs Championship Rugby League.
# Ref3: McMahon et al. 2019 - RSImod levels in Rugby League.
# Ref4: Female Gaelic Football 2024 - sport-specific jump profiling context.
# Ref5: Maastricht University - CMJ vs SJ (EUR / elastic utilization).
# Ref6: Healy et al. 2017 - DJ RSI strategy and contact-time interpretation.

EARTH_GRAVITY = 9.81

# "Excellent" is used here as the product-facing z=+1 anchor because the coach
# wants z=0 to represent the reference average and z=+1 to represent a
# practically "good" threshold in the radar.
# `EXTERNAL_BENCHMARKS` quedo eliminado. Derivaba el desvio como
# `excellent - mean`, que no es un desvio sino aproximadamente dos o tres:
# medido contra la muestra real quedaba inflado entre 1.9x y 2.3x, con el
# efecto de que ningun atleta podia alcanzar z >= 1 en las metricas que lo
# usaban. Las referencias publicadas, con su desvio real y su procedencia
# declarada, viven ahora en modules/zscore_sources.py.

METRIC_LABELS = {
    "SJ_cm": "SJ",
    "CMJ_cm": "CMJ",
    "DJ_cm": "DJ height",
    "DJ_RSI": "DJ RSI",
    "DRI": "DRI",
    "DJ_tc_ms": "Tiempo de contacto",
    "TC_inv_Z": "Tiempo de contacto",
    "IMTP_relPF": IMTP_REL_GROSS_LABEL,
    "IMTP_relPF_net": IMTP_REL_NET_LABEL,
    "IMTP_N": "IMTP",
    "EUR": "EUR",
    "DSI": "DSI",
    "Jump_Momentum": "Jump Momentum",
    "CMJ_rel_impulse": "Impulso Relativo Propulsivo",
    "CMJ_RSI": CMJ_RSI_VALKYRIA_LABEL,
    "CMJ_mRSI": CMJ_MRSI_LABEL,
}

PRIMARY_PROFILE_SOURCE_COLUMNS = ("CMJ_cm", "SJ_cm", "DJ_cm", "DJ_tc_ms", "IMTP_N")

VARIABLE_META: dict[str, dict[str, object]] = {
    "CMJ_cm": {
        "label": "CMJ",
        "higher_is_better": True,
        "fallback_pct": 1.5,
        "fmt": "{:.1f}",
        "enabled_default": True,
    },
    "SJ_cm": {
        "label": "SJ",
        "higher_is_better": True,
        "fallback_pct": 1.5,
        "fmt": "{:.1f}",
        "enabled_default": True,
    },
    "DJ_cm": {
        "label": "DJ",
        "higher_is_better": True,
        "fallback_pct": 1.5,
        "fmt": "{:.1f}",
        "enabled_default": True,
    },
    "DJ_RSI": {
        "label": "DJ RSI",
        "higher_is_better": True,
        "fallback_pct": 2.0,
        "fmt": "{:.2f}",
        "enabled_default": True,
    },
    "DJ_tc_ms": {
        "label": "Tiempo de contacto",
        "higher_is_better": False,
        "fallback_pct": 2.0,
        "fmt": "{:.0f}",
        "enabled_default": True,
    },
    "IMTP_N": {
        "label": "IMTP",
        "higher_is_better": True,
        "fallback_pct": 2.0,
        "fmt": "{:.0f}",
        "enabled_default": True,
    },
    "IMTP_relPF": {
        "label": IMTP_REL_GROSS_LABEL,
        "higher_is_better": True,
        "fallback_pct": 2.0,
        "fmt": "{:.2f}",
        "enabled_default": True,
    },
    "IMTP_relPF_net": {
        "label": IMTP_REL_NET_LABEL,
        "higher_is_better": True,
        "fallback_pct": 2.0,
        "fmt": "{:.2f}",
        "enabled_default": True,
    },
    # EUR y DSI son cocientes, no cualidades: pueden subir porque bajo el
    # denominador. EUR = CMJ/SJ sube si cae el SJ; DSI = CMJ_PF/IMTP_N sube si
    # cae la fuerza isometrica. Marcarlos "higher_is_better" hacia que el motor
    # temporal reportara "mejora relevante" ante una perdida real. Por eso van
    # como context_dependent: se informa la magnitud del cambio, no un juicio
    # de mejora o caida.
    "EUR": {
        "label": "EUR (ratio)",
        "higher_is_better": True,
        "direction": "context_dependent",
        "fallback_pct": 2.0,
        "fmt": "{:.3f}",
        "enabled_default": True,
    },
    "DSI": {
        "label": "DSI",
        "higher_is_better": True,
        "direction": "context_dependent",
        "fallback_pct": 3.0,
        "fmt": "{:.2f}",
        "enabled_default": False,
    },
    "CMJ_rel_impulse": {
        "label": "Impulso Relativo Propulsivo",
        "higher_is_better": True,
        "fallback_pct": 2.0,
        "fmt": "{:.2f}",
        "enabled_default": False,
    },
}

TEMPORAL_SIGNAL_BADGES = {
    "mejora relevante": "↑ mejora relevante",
    "caida relevante": "↓ caida relevante",
    "sin cambio relevante": "~ sin cambio relevante",
    "sin dato anterior": "— sin dato anterior",
    # Para ratios: se informa que hubo un cambio relevante sin calificarlo,
    # porque el signo por si solo no distingue mejora de perdida.
    "cambio relevante sin direccion": "± cambio relevante — leer numerador y denominador",
    "sin cambio relevante sin direccion": "~ sin cambio relevante",
    "no comparable por impulso": "✕ no comparable: altura por impulso inconsistente",
    ERA_CHANGE_SIGNAL: f"✕ {ERA_CHANGE_NOTE}",
}

NO_IMPULSE_COMPARISON_SIGNAL = "no comparable por impulso"

# Formato de la serie por tiempo de vuelo en la tabla de cambios. No va en
# VARIABLE_META a proposito: esa tabla alimenta z, radar y comparaciones por
# defecto, y esta serie solo se compara vuelo contra vuelo.
FLIGHT_TIME_VARIABLE_META: dict[str, dict[str, object]] = {
    column: {
        "label": f"{test} ({FLIGHT_TIME_LABEL})",
        "higher_is_better": True,
        "fallback_pct": 1.5,
        "fmt": "{:.1f}",
    }
    for test, column in FLIGHT_TIME_HEIGHT_COLUMNS.items()
}


def _variable_direction(meta: dict[str, object]) -> str:
    """Direccion interpretativa de una variable temporal.

    Cae a `higher_is_better`/`lower_is_better` para mantener el comportamiento
    de las variables simples; `context_dependent` es el caso de los cocientes.
    """
    declared = str(meta.get("direction") or "").strip()
    if declared:
        return declared
    return "higher_is_better" if bool(meta.get("higher_is_better")) else "lower_is_better"

BASELINE_MIN_VALID = 3
BASELINE_METHOD = "Promedio de las primeras 3 tomas validas previas"
BASELINE_SIGNAL_BADGES = {
    "mejora vs baseline": "+ mejora vs baseline",
    "caida vs baseline": "- caida vs baseline",
    "sin cambio vs baseline": "~ sin cambio vs baseline",
    "cambio vs baseline sin direccion": "± cambio vs baseline — leer numerador y denominador",
    "baseline insuficiente": "baseline insuficiente",
    "sin dato actual": "sin dato actual",
    ERA_CHANGE_SIGNAL: "✕ no comparable (cruza era)",
}
BASELINE_DISPLAY_COLUMNS = ["Variable", "Actual", "Baseline", "Delta abs", "Delta %", "Threshold", "Metodo", "Senal"]

SEMAPHORE_LABELS = (
    (1.0, "Verde"),
    (0.0, "Amarillo"),
    (-1.0, "Naranja"),
    (-math.inf, "Rojo"),
)

# Perfil de reactividad: patrones que `_pattern_matches` puede detectar.
REACTIVITY_PATTERN_CODES = ("A", "B", "E")

PATTERN_LIBRARY = {
    "A": {
        "label": "Patrón A - Fuerza/propulsión con SSC rápido limitado",
        "phys": "Mejor capacidad concentrica/propulsiva relativa, con menor expresion en SSC rapido.",
        "bio": "El SJ disponible supera la expresión reactiva rápida; conviene leerlo junto con el resto de la batería.",
        "train": "Fast SSC, stiffness util, pogos, drop jumps dosificados, sprints cortos, fuerza con intencion alta y bajo lastre.",
        "summary_short": "Buen perfil concentrico con rezago reactivo rapido.",
        "summary_athlete": "Tenes una base concentrica util, pero hoy la reaccion rapida en contactos breves aparece mas limitada.",
        "summary_client": "Hay una base de fuerza/propulsion util, con margen para mejorar la reaccion rapida y la calidad de contacto.",
        "summary_professional": "Se observa mejor salida concentrica relativa con menor expresion del SSC rapido; conviene priorizar contacto y transferencia reactiva sin cerrar la lectura de fuerza base solo con este patron.",
        "kpi_to_track": ["DJ_RSI", "DJ_tc_ms", "DRI"],
    },
    "B": {
        "label": "Patrón B - Reactivo relativo con base concéntrica limitada",
        "phys": "DJ RSI relativamente mejor que SJ en esta foto, con base concentrica menos destacada.",
        "bio": "La respuesta rapida disponible conviene validarla junto con altura de DJ, tiempo de contacto y DRI antes de cerrarla como fortaleza global.",
        "train": "Trabajo de fuerza maxima y potencia concentrica, sentadilla pesada, hip thrust, saltos con carga.",
        "summary_short": "Buen componente reactivo con base concentrica limitada.",
        "summary_athlete": "Respondés bien en acciones rapidas, pero todavia falta mas base de fuerza para sostener mejor esa reaccion.",
        "summary_client": "La reactividad aparece bien expresada, aunque la base concentrica todavia puede crecer para darle mas sostén al perfil.",
        "summary_professional": "Hay una senal reactiva relativa por DJ RSI, con menor SJ; conviene validarla con altura/contacto/DRI y reforzar fuerza base.",
        "kpi_to_track": ["SJ_cm", "CMJ_cm", "IMTP_relPF"],
    },
    "C": {
        "label": "Patrón C - Salida vertical con déficit isométrico relativo",
        "phys": "Buena expresion vertical relativa con IMTP relPF por debajo de la referencia disponible.",
        "bio": "La salida vertical se sostiene mejor que la referencia de fuerza base disponible.",
        "train": "Fuerza maxima, IMTP-specific, isometricos en angulo de trabajo funcional.",
        "summary_short": "Salida explosiva presente con base isometrica relativa rezagada.",
        "summary_athlete": "Hoy mostras una buena salida explosiva, pero la base de fuerza isometrica relativa aparece por debajo de lo deseado.",
        "summary_client": "Hay una salida explosiva util, aunque la base de fuerza todavia parece corta para sostener mejor esa expresion.",
        "summary_professional": "La salida vertical se conserva, pero la fuerza base relativa aparece rezagada; priorizar fuerza maxima e isometricos especificos.",
        "kpi_to_track": ["IMTP_relPF", "IMTP_N", "DSI"],
    },
    "D": {
        "label": "Patrón D - Déficit neuromuscular global",
        "phys": "Las variables disponibles muestran un rezago amplio del perfil actual.",
        "bio": "Las variables disponibles sugieren limitaciones compartidas en fuerza y expresión del salto, con interpretación más firme si la batería está completa.",
        "train": "Priorizar base general y progresión conservadora antes de complejizar el bloque, especialmente si la batería actual es parcial.",
        "summary_short": "Varias variables disponibles quedan por debajo de la referencia.",
        "summary_athlete": "Hoy varias cualidades disponibles aparecen por debajo de la referencia, por lo que conviene reconstruir base antes de pedir mas complejidad.",
        "summary_client": "El perfil actual muestra varias senales por debajo de la referencia y pide consolidar bases antes de sumar mas exigencia.",
        "summary_professional": "Las variables disponibles del radar quedan deprimidas en conjunto; conviene priorizar acumulación general y progresión reactiva conservadora, con más cautela si la batería es parcial.",
        "kpi_to_track": ["CMJ_cm", "SJ_cm", "DJ_RSI", "IMTP_relPF"],
    },
    "E": {
        "label": "Patrón E - CMJ menor que SJ",
        "phys": "El CMJ no supera al SJ, lo que sugiere menor aprovechamiento del contramovimiento en este test.",
        "bio": "El SSC lento no esta agregando impulso util; conviene revisar tecnica, fatiga y estrategia de contramovimiento.",
        "train": "Revisar tecnica de CMJ, control de fatiga y progresion de SSC lento antes de escalar el trabajo reactivo.",
        "summary_short": "CMJ por debajo de SJ: alerta sobre uso ineficiente del contramovimiento.",
        "summary_athlete": "Hoy el salto con contramovimiento no mejora al SJ, asi que conviene revisar tecnica, fatiga y calidad del gesto antes de exigir mas reactividad.",
        "summary_client": "El uso del contramovimiento aparece ineficiente en esta medicion; conviene validar tecnica, contexto y fatiga antes de sacar conclusiones fuertes.",
        "summary_professional": "CMJ < SJ sugiere una señal anomala o un deficit del SSC lento; confirmar tecnica, familiarizacion, fatiga y coherencia con el resto del bloque.",
        "kpi_to_track": ["EUR", "CMJ_cm", "SJ_cm", "DJ_RSI"],
        "note": "Nota: CMJ < SJ. El atleta no aprovecha eficientemente el ciclo estiramiento-acortamiento en este test. Revisar fatiga acumulada, tecnica de CMJ o deficit especifico de SSC lento.",
        "bio_dj_rsi_high": "Buena rigidez muscular funcional en SSC rapido, pero el CMJ < SJ indica que el ciclo de estiramiento no esta potenciando el salto con contramovimiento. Posible dominancia reactiva con limitacion en SSC lento.",
        "bio_sj_high": "Buena capacidad concentrica en SJ, pero el CMJ no supera al SJ, lo que indica que el contramovimiento no genera impulso adicional util. Revisar tecnica, fatiga o deficit de stiffness en SSC lento.",
    },
}

NEUROMUSCULAR_PATTERN_FIELDS = (
    "label",
    "phys",
    "bio",
    "train",
    "summary_short",
    "summary_athlete",
    "summary_client",
    "summary_professional",
    "kpi_to_track",
)

RADAR_FULL_AXES = (
    ("SJ", "SJ_cm", "cm", "SJ_Z"),
    ("CMJ", "CMJ_cm", "cm", "CMJ_Z"),
    ("DJ height", "DJ_cm", "cm", "DJ_height_Z"),
    ("DJ RSI", "DJ_RSI", "m/s", "DJ_RSI_Z"),
    ("Tiempo de contacto", "DJ_tc_ms", "ms", "TC_inv_Z"),
    ("IMTP relPF", "IMTP_relPF", "N/kg", "IMTP_relPF_Z"),
)

RADAR_NO_IMTP_AXES = (
    ("SJ", "SJ_cm", "cm", "SJ_Z"),
    ("CMJ", "CMJ_cm", "cm", "CMJ_Z"),
    ("DJ height", "DJ_cm", "cm", "DJ_height_Z"),
    ("DJ RSI", "DJ_RSI", "m/s", "DJ_RSI_Z"),
)

# Reemplaza al CMJ por impulso cuando ese z no se puede usar (p. ej. la era
# Involution todavia no tiene 8 atletas): el vuelo se compara entre eras.
RADAR_CMJ_FLIGHT_AXIS = ("CMJ (vuelo)", "CMJ_ft_cm", "cm", "CMJ_ft_Z")

RADAR_NO_DJ_AXES = (
    ("SJ", "SJ_cm", "cm", "SJ_Z"),
    ("CMJ", "CMJ_cm", "cm", "CMJ_Z"),
    ("IMTP relPF", "IMTP_relPF", "N/kg", "IMTP_relPF_Z"),
)

COMPOSITE_PROFILE_METRICS = (
    ("SJ", "SJ_cm", "cm", "SJ_Z", 1),
    ("CMJ", "CMJ_cm", "cm", "CMJ_Z", 1),
    ("DJ", "DJ_cm", "cm", "DJ_height_Z", 1),
    ("DRI", "DRI", "", "DRI_Z", 3),
    ("Tiempo de contacto", "DJ_tc_ms", "ms", "TC_inv_Z", 0),
    ("EUR", "EUR", "ratio", "EUR_Z", 3),
    ("IMTP", "IMTP_relPF", "N/kg", "IMTP_relPF_Z", 2),
)

COMPOSITE_PROFILE_DIRECTIONS = {
    "SJ_cm": "higher_is_better",
    "CMJ_cm": "higher_is_better",
    "DJ_cm": "higher_is_better",
    "DRI": "higher_is_better",
    "DJ_tc_ms": "lower_is_better_inverted_z",
    "EUR": "context_dependent",
    "IMTP_relPF": "higher_is_better",
    "IMTP_N": "higher_is_better",
}

DJ_DROP_HEIGHT_BACKFILL_COLUMNS = (
    "Athlete",
    "Date",
    "DJ_drop_height_cm",
    "DJ_cm",
    "DJ_tc_ms",
    "DJ_RSI",
    "DRI",
)

# Altura de caida real medida en banco (30 cm) salvo estos atletas, que
# testearon con banco de 40 cm. Usado para completar DJ_drop_height_cm en
# evaluaciones historicas que no la registraron en su momento.
DJ_DROP_HEIGHT_ATHLETE_OVERRIDES_CM: dict[str, float] = {
    "christian heredia": 40.0,
    "agustin esterman": 40.0,
}


def _fold_athlete_key(value: object) -> str:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return ""
    text = " ".join(str(value).strip().split())
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).casefold()


def resolve_dj_drop_height_cm(athlete: object, default_drop_height_cm: float = 30.0) -> float:
    """Altura de caida real para un atleta: override conocido o default de banco."""
    return DJ_DROP_HEIGHT_ATHLETE_OVERRIDES_CM.get(_fold_athlete_key(athlete), float(default_drop_height_cm))


def resolve_dj_drop_height_series(athlete_series: pd.Series, default_drop_height_cm: float = 30.0) -> pd.Series:
    """Serie de alturas de caida reales alineada a una columna Athlete."""
    default_value = float(default_drop_height_cm)
    return athlete_series.map(lambda name: resolve_dj_drop_height_cm(name, default_value)).astype(float)

ZSCORE_ALIAS_GROUPS = (
    ("DJ_height_Z", "DJ_Z"),
    ("TC_inv_Z", "DJtc_Z"),
    ("IMTP_relPF_Z", "IMTP_Z"),
)

NEUROMUSCULAR_QUADRANT_NEUTRAL_BAND = 0.35

# Los patrones usaban +/-0.5 mientras los cuadrantes usaban +/-0.35 sobre los
# mismos ejes, asi que un atleta con SJ_z = 0.42 quedaba "alto" en el cuadrante
# y "neutro" para el patron. Se derivan de la misma constante para que no
# vuelvan a divergir.
PATTERN_SIGNAL_BAND = NEUROMUSCULAR_QUADRANT_NEUTRAL_BAND

_NEUROMUSCULAR_QUADRANT_ZONE_META = {
    "low": {
        "label": "bajo",
        "code_suffix": "low",
    },
    "mid": {
        "label": "intermedio",
        "code_suffix": "mid",
    },
    "high": {
        "label": "alto",
        "code_suffix": "high",
    },
    "missing": {
        "label": "sin dato",
        "code_suffix": "missing",
    },
}

COMPOSITE_PROFILE_SUPPORT_FIELDS = (
    "DJ_drop_height_cm",
    "DJ_RSI",
    "DJ_RSI_Z",
    "TC_inv_Z",
    "DSI",
    "Jump_Momentum",
    "Jump_Momentum_Z",
    "CMJ_rel_impulse",
    "CMJ_rel_impulse_Z",
    "IMTP_N",
    "BW_kg",
)

PROFILE_SOURCE_CONFIG = {
    "latest_valid_row": {
        "label": "Ultima evaluacion valida",
        "note": "El perfil surge de una unica evaluacion valida.",
        "is_composite": False,
    },
    "composite_snapshot": {
        "label": "Perfil compuesto",
        "note": "El perfil combina las ultimas metricas validas disponibles por variable. Puede incluir datos de fechas distintas.",
        "is_composite": True,
    },
    "unknown": {
        "label": "Fuente no determinada",
        "note": "No se pudo determinar con claridad la fuente del perfil.",
        "is_composite": False,
    },
}

PROFILE_SOURCE_DATE_FIELDS = (
    ("SJ_cm", ("SJ_cm",)),
    ("CMJ_cm", ("CMJ_cm",)),
    ("DJ_cm", ("DJ_cm",)),
    ("DJ_RSI", ("DJ_RSI",)),
    ("DJ_tc_ms", ("DJ_tc_ms",)),
    ("DRI", ("DRI",)),
    ("EUR", ("EUR",)),
    ("IMTP_relPF", ("IMTP_relPF", "IMTP_N")),
    ("DSI", ("DSI",)),
)

EUR_PROFILE_THRESHOLDS = (
    (1.10, "Reactivo"),
    (1.00, "Mixto"),
)


def filter_by_source(frame: pd.DataFrame | None, source: str | None) -> pd.DataFrame | None:
    """Recorta un frame de evaluaciones a una unica fuente de medicion.

    Con `source=None` devuelve el frame tal cual. Un frame sin columna
    `Source` se considera historico y por lo tanto de plataforma. `None`
    se propaga como `None`: convertirlo en un DataFrame() vacio rompia el
    patron `if jdf is not None` que usan todos los llamadores (KeyError
    en accesos como `jdf["Athlete"]` contra un frame sin columnas).
    """
    if frame is None:
        return None
    if frame.empty or source is None:
        return frame

    target = normalize_source(source)
    if "Source" not in frame.columns:
        return frame if target == DEFAULT_SOURCE else frame.iloc[0:0]
    return frame[frame["Source"].map(normalize_source) == target]


def available_sources(frame: pd.DataFrame | None) -> list[str]:
    """Fuentes presentes en el frame, en orden canonico."""
    if frame is None or frame.empty:
        return []
    if "Source" not in frame.columns:
        return [DEFAULT_SOURCE]
    present = set(frame["Source"].map(normalize_source).dropna())
    return [source for source in SOURCE_ORDER if source in present]


def _numeric_series(frame: pd.DataFrame, column: str) -> pd.Series:
    if column not in frame.columns:
        return pd.Series(np.nan, index=frame.index, dtype=float)
    return pd.to_numeric(frame[column], errors="coerce")


def _coalesced_numeric_value(row: pd.Series | dict[str, object], *columns: str) -> float | None:
    row_series = row if isinstance(row, pd.Series) else pd.Series(row)
    for column in columns:
        value = pd.to_numeric(pd.Series([row_series.get(column)]), errors="coerce").iloc[0]
        if pd.notna(value):
            return float(value)
    return None


def _coalesced_numeric_series(frame: pd.DataFrame, *columns: str) -> pd.Series:
    result = pd.Series(np.nan, index=frame.index, dtype=float)
    for column in columns:
        if column not in frame.columns:
            continue
        result = result.combine_first(pd.to_numeric(frame[column], errors="coerce"))
    return result.astype(float)


def _zscore_aliases(z_col: str) -> tuple[str, ...]:
    canonical = z_col
    for group in ZSCORE_ALIAS_GROUPS:
        if z_col in group:
            canonical = group[0]
            break
    aliases = [canonical]
    for group in ZSCORE_ALIAS_GROUPS:
        if canonical == group[0]:
            aliases.extend(column for column in group[1:])
            break
    return tuple(dict.fromkeys(aliases))


def resolve_zscore(row: pd.Series | dict[str, object], canonical_field: str) -> float | None:
    """Resolve a canonical z-score from the current field or approved legacy aliases."""
    row_series = row if isinstance(row, pd.Series) else pd.Series(row or {}, dtype=object)
    return _coalesced_numeric_value(row_series, *_zscore_aliases(str(canonical_field)))


def _eur_profile_label_from_ratio(eur_ratio: object) -> str:
    numeric = pd.to_numeric(pd.Series([eur_ratio]), errors="coerce").iloc[0]
    if pd.isna(numeric):
        return "Sin datos"
    ratio = float(numeric)
    for threshold, label in EUR_PROFILE_THRESHOLDS:
        if ratio >= threshold:
            return label
    return "Base de Fuerza"


def _eur_profile_from_row(row: pd.Series | dict[str, object]) -> str:
    row_series = row if isinstance(row, pd.Series) else pd.Series(row or {}, dtype=object)
    for field in ("EUR_Profile", "EUR_based_profile", "NM_Profile"):
        value = str(row_series.get(field) or "").strip()
        if value:
            return value
    return _eur_profile_label_from_ratio(row_series.get("EUR"))


def _coerce_quadrant_z(value: object) -> float | None:
    numeric = pd.to_numeric(pd.Series([value]), errors="coerce").iloc[0]
    if pd.isna(numeric):
        return None
    return float(numeric)


def _quadrant_zone(value: float | None, neutral_band: float) -> str:
    if value is None:
        return "missing"
    if value <= -neutral_band:
        return "low"
    if value >= neutral_band:
        return "high"
    return "mid"


def classify_neuromuscular_quadrant(
    x_z: object,
    y_z: object,
    neutral_band: float = NEUROMUSCULAR_QUADRANT_NEUTRAL_BAND,
) -> dict[str, object]:
    """Classify a neuromuscular quadrant with a shared neutral band."""
    band = _coerce_quadrant_z(neutral_band)
    if band is None or band <= 0:
        band = NEUROMUSCULAR_QUADRANT_NEUTRAL_BAND

    x_value = _coerce_quadrant_z(x_z)
    y_value = _coerce_quadrant_z(y_z)
    x_zone = _quadrant_zone(x_value, band)
    y_zone = _quadrant_zone(y_value, band)

    if "missing" in (x_zone, y_zone):
        return {
            "x_z": x_value,
            "y_z": y_value,
            "x_zone": x_zone,
            "y_zone": y_zone,
            "quadrant_code": "missing",
            "quadrant_label": "Datos insuficientes",
            "interpretation": "Faltan datos numericos suficientes para ubicar el punto en el cuadrante.",
            "neutral_band": band,
        }

    zone_pair = (x_zone, y_zone)
    labels = _NEUROMUSCULAR_QUADRANT_ZONE_META
    quadrant_code = f"{labels[x_zone]['code_suffix']}_{labels[y_zone]['code_suffix']}"
    quadrant_label_map = {
        ("high", "high"): "Ambos altos",
        ("low", "high"): "X bajo / Y alto",
        ("high", "low"): "X alto / Y bajo",
        ("low", "low"): "Ambos bajos",
        ("mid", "mid"): "Ambos en banda media",
        ("mid", "high"): "X intermedio / Y alto",
        ("high", "mid"): "X alto / Y intermedio",
        ("low", "mid"): "X bajo / Y intermedio",
        ("mid", "low"): "X intermedio / Y bajo",
    }
    interpretation_map = {
        ("high", "high"): "Ambos ejes quedan por encima de la banda neutral.",
        ("low", "high"): "El eje X queda bajo y el eje Y alto respecto a la banda neutral.",
        ("high", "low"): "El eje X queda alto y el eje Y bajo respecto a la banda neutral.",
        ("low", "low"): "Ambos ejes quedan por debajo de la banda neutral.",
        ("mid", "mid"): "Ambos ejes quedan dentro de la banda neutral.",
        ("mid", "high"): "El eje Y queda alto y el eje X permanece en banda neutral.",
        ("high", "mid"): "El eje X queda alto y el eje Y permanece en banda neutral.",
        ("low", "mid"): "El eje X queda bajo y el eje Y permanece en banda neutral.",
        ("mid", "low"): "El eje Y queda bajo y el eje X permanece en banda neutral.",
    }

    return {
        "x_z": x_value,
        "y_z": y_value,
        "x_zone": x_zone,
        "y_zone": y_zone,
        "quadrant_code": quadrant_code,
        "quadrant_label": quadrant_label_map[zone_pair],
        "interpretation": interpretation_map[zone_pair],
        "neutral_band": band,
    }


def _normalize_profile_source(value: object) -> str:
    source = str(value or "").strip()
    return source if source in PROFILE_SOURCE_CONFIG else "unknown"


def _format_profile_source_iso_date(value: object) -> str:
    text = str(value or "").strip()
    if len(text) >= 10 and text[4:5] == "-" and text[7:8] == "-":
        parsed = pd.to_datetime(text, errors="coerce")
    else:
        parsed = pd.to_datetime(value, errors="coerce", dayfirst=True)
    return parsed.strftime("%Y-%m-%d") if pd.notna(parsed) else "-"


def _profile_source_dates_from_row(row: pd.Series | dict[str, object]) -> dict[str, str]:
    row_series = row if isinstance(row, pd.Series) else pd.Series(row or {}, dtype=object)
    row_date_iso = _format_profile_source_iso_date(row_series.get("Date"))
    source_dates: dict[str, str] = {}

    for metric_key, value_columns in PROFILE_SOURCE_DATE_FIELDS:
        value = _coalesced_numeric_value(row_series, *value_columns)
        if value is None:
            continue

        source_date = "-"
        for value_col in value_columns:
            source_date = (
                row_series.get(f"{value_col}__source_date_iso")
                or row_series.get(f"{value_col}__source_date")
                or source_date
            )
            if str(source_date).strip() and str(source_date).strip() != "-":
                break
        if (not str(source_date).strip()) or str(source_date).strip() == "-":
            source_date = row_date_iso

        iso_date = _format_profile_source_iso_date(source_date)
        if iso_date != "-":
            source_dates[metric_key] = iso_date

    return source_dates


def _infer_profile_source(
    row: pd.Series | dict[str, object],
    *,
    context: dict[str, object] | None = None,
    profile_source_dates: dict[str, str] | None = None,
) -> str:
    row_series = row if isinstance(row, pd.Series) else pd.Series(row or {}, dtype=object)
    explicit_source = _normalize_profile_source((context or {}).get("profile_source"))
    if explicit_source != "unknown":
        return explicit_source

    if bool(row_series.get("Profile_Composed")):
        return "composite_snapshot"

    has_metric_source_fields = any(
        str(column).endswith("__source_date") or str(column).endswith("__source_date_iso")
        for column in row_series.index
    )
    source_dates = dict(profile_source_dates or {})
    if has_metric_source_fields and source_dates:
        return "composite_snapshot"

    if pd.notna(pd.to_datetime(row_series.get("Date"), errors="coerce")):
        return "latest_valid_row"

    return "unknown"


def _normalize_eur_series_to_ratio(series: pd.Series) -> pd.Series:
    """Normalize EUR values to a canonical CMJ/SJ ratio."""
    result = pd.to_numeric(series, errors="coerce")
    pct_mask = result > 5
    result.loc[pct_mask] = 1 + (result.loc[pct_mask] / 100)
    return result.round(3)


def _round_column(frame: pd.DataFrame, column: str, digits: int) -> None:
    if column in frame.columns:
        frame[column] = pd.to_numeric(frame[column], errors="coerce").round(digits)


# El z de serie propia, el fallback al dataset entero y la cohorte por filas
# quedaron eliminados: la referencia la resuelve `modules.reference_engine`
# (una toma por atleta, por era y sexo).


def _profile_lookup(profile_df: pd.DataFrame | None) -> dict[str, dict[str, object]]:
    """Indexa el perfil por atleta para consultarlo fila a fila."""
    if profile_df is None or profile_df.empty or "Athlete" not in profile_df.columns:
        return {}
    lookup: dict[str, dict[str, object]] = {}
    for _, row in profile_df.iterrows():
        key = str(row.get("Athlete") or "").strip()
        if key:
            lookup[key] = row.to_dict()
    return lookup


def calc_eur(df: pd.DataFrame) -> pd.DataFrame:
    """Canonical EUR as a CMJ/SJ ratio."""
    if "EUR" in df.columns:
        df["EUR"] = _normalize_eur_series_to_ratio(df["EUR"])
    if {"CMJ_cm", "SJ_cm"}.issubset(df.columns):
        cmj = _numeric_series(df, "CMJ_cm")
        sj = _numeric_series(df, "SJ_cm")
        mask = cmj.notna() & sj.notna() & (sj != 0)
        df.loc[mask, "EUR"] = (cmj.loc[mask] / sj.loc[mask]).round(3)
    return df


def promote_legacy_dri_to_dj_rsi(df: pd.DataFrame) -> pd.DataFrame:
    """Move legacy DRI values into DJ_RSI when no drop-height context exists."""
    legacy_dri = _numeric_series(df, "DRI")
    dj_rsi = _numeric_series(df, "DJ_RSI")
    drop_height_cm = _numeric_series(df, "DJ_drop_height_cm")
    legacy_mask = dj_rsi.isna() & legacy_dri.notna() & (drop_height_cm.isna() | (drop_height_cm <= 0))
    if legacy_mask.any():
        df.loc[legacy_mask, "DJ_RSI"] = legacy_dri.loc[legacy_mask].round(3)
    return df


def calc_dj_rsi(df: pd.DataFrame) -> pd.DataFrame:
    """Canonical DJ RSI in m/s using jump height (m) / contact time (s)."""
    if {"DJ_cm", "DJ_tc_ms"}.issubset(df.columns):
        dj_height_m = _numeric_series(df, "DJ_cm") / 100
        dj_tc_s = _numeric_series(df, "DJ_tc_ms") / 1000
        mask = dj_height_m.notna() & dj_tc_s.notna() & (dj_tc_s > 0)
        df.loc[mask, "DJ_RSI"] = (dj_height_m.loc[mask] / dj_tc_s.loc[mask]).round(3)
    return df


def dj_drop_height_backfill_mask(df: pd.DataFrame | None) -> pd.Series:
    if df is None:
        return pd.Series(dtype=bool)
    if df.empty:
        return pd.Series(False, index=df.index, dtype=bool)
    if not {"DJ_cm", "DJ_tc_ms"}.issubset(df.columns):
        return pd.Series(False, index=df.index, dtype=bool)

    dj_height_cm = _numeric_series(df, "DJ_cm")
    dj_tc_ms = _numeric_series(df, "DJ_tc_ms")
    raw_dj_mask = dj_height_cm.notna() & dj_tc_ms.notna()

    if "DJ_drop_height_cm" not in df.columns:
        return raw_dj_mask

    drop_height_cm = _numeric_series(df, "DJ_drop_height_cm")
    return raw_dj_mask & (drop_height_cm.isna() | (drop_height_cm <= 0))


def build_dj_drop_height_backfill_candidates(df: pd.DataFrame | None) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame(columns=list(DJ_DROP_HEIGHT_BACKFILL_COLUMNS))

    mask = dj_drop_height_backfill_mask(df)
    candidate_cols = [col for col in DJ_DROP_HEIGHT_BACKFILL_COLUMNS if col in df.columns]
    candidates = df.loc[mask, candidate_cols].copy()

    for col in DJ_DROP_HEIGHT_BACKFILL_COLUMNS:
        if col not in candidates.columns:
            candidates[col] = np.nan

    if "Date" in candidates.columns:
        candidates["Date"] = pd.to_datetime(candidates["Date"], errors="coerce").dt.normalize()

    return candidates[list(DJ_DROP_HEIGHT_BACKFILL_COLUMNS)].reset_index(drop=True)


def calc_dri(df: pd.DataFrame) -> pd.DataFrame:
    """DRI 2026 using drop height + jump height over gravity and contact time squared.

    Preserva el DRI existente (legado o ya calculado) en filas donde todavia
    no hay DJ_drop_height_cm disponible: antes se pisaba con NaN de entrada,
    lo que borraba el historico previo al backfill de altura de caida en
    cada recalculo de jump_df.
    """
    existing_dri = _numeric_series(df, "DRI").round(3)
    df["DRI"] = existing_dri
    if {"DJ_drop_height_cm", "DJ_cm", "DJ_tc_ms"}.issubset(df.columns):
        dj_height_cm = _numeric_series(df, "DJ_cm")
        dj_tc_ms = _numeric_series(df, "DJ_tc_ms")
        drop_height_m = _numeric_series(df, "DJ_drop_height_cm") / 100
        dj_height_m = dj_height_cm / 100
        dj_tc_s = dj_tc_ms / 1000
        mask = (
            drop_height_m.notna()
            & (drop_height_m > 0)
            & dj_height_m.notna()
            & dj_tc_s.notna()
            & (dj_tc_s > 0)
        )
        df.loc[mask, "DRI"] = (
            (drop_height_m.loc[mask] + dj_height_m.loc[mask])
            / (EARTH_GRAVITY * (dj_tc_s.loc[mask] ** 2))
        ).round(3)
    return df


# `calc_mrsi` quedo eliminada junto con la metrica. Requeria `TTT_s`/`TTT_ms`
# (time to takeoff), que ningun parser producia ni el esquema persistia, asi
# que mRSI y mRSI_Z fueron siempre NaN y el radar caia invariablemente por la
# rama "TTT no disponible". Para reintroducir RSImod hay que capturar TTT
# primero: la metrica sin ese dato no es calculable.


def calc_dsi(df: pd.DataFrame) -> pd.DataFrame:
    """DSI using propulsive CMJ max force divided by IMTP peak force."""
    if {"CMJ_propulsive_PF_N", "IMTP_N"}.issubset(df.columns):
        cmj_pf = _numeric_series(df, "CMJ_propulsive_PF_N")
        imtp = _numeric_series(df, "IMTP_N")
        mask = cmj_pf.notna() & imtp.notna() & (imtp > 0)
        df.loc[mask, "DSI"] = (cmj_pf.loc[mask] / imtp.loc[mask]).round(3)
    return df


def calc_imtp_rel_pf(df: pd.DataFrame) -> pd.DataFrame:
    """Fuerza relativa IMTP bruta (PF/masa) y neta ((PF - BW*g)/masa), N/kg.

    Delegada a `modules.evaluation_rules` (regla unica para toda la app).
    """
    return calc_imtp_relative_force(df)


RELATIVE_METRIC_COLUMNS = ("IMTP_relPF", "IMTP_relPF_net", "Jump_Momentum")


def sanitize_body_weight(df: pd.DataFrame) -> pd.DataFrame:
    """Peso fuera de 30-200 kg (incluido 0) pasa a vacio y bloquea relativas.

    Una metrica relativa ya calculada con ese peso (por ejemplo, la que trae
    un frame previamente preparado o un CSV) tambien se anula.
    """
    if "BW_kg" not in df.columns:
        return df
    raw = pd.to_numeric(df["BW_kg"], errors="coerce")
    clean = sanitize_bw_kg_series(raw)
    invalid = raw.notna() & clean.isna()
    df["BW_kg"] = clean
    if invalid.any():
        for column in RELATIVE_METRIC_COLUMNS:
            if column in df.columns:
                df.loc[invalid, column] = np.nan
    return df


def calc_jump_momentum(df: pd.DataFrame) -> pd.DataFrame:
    """Jump momentum in kg.m/s using body mass and CMJ-derived takeoff velocity."""
    if "CMJ_cm" in df.columns and ("BW_kg" in df.columns or "BW_kg_imputed" in df.columns):
        bw = effective_bw_kg_series(df)
        cmj_height_m = _numeric_series(df, "CMJ_cm") / 100
        mask = bw.notna() & cmj_height_m.notna() & (cmj_height_m >= 0)
        df.loc[mask, "Jump_Momentum"] = (
            bw.loc[mask] * np.sqrt(2 * EARTH_GRAVITY * cmj_height_m.loc[mask])
        ).round(1)
    return df


def calc_zscores(df: pd.DataFrame, profile_df: pd.DataFrame | None = None) -> pd.DataFrame:
    """z-scores contra la referencia que corresponde a cada toma.

    La decision vive en `modules.reference_engine`: literatura (si la
    poblacion y la era coinciden), cohorte Deporte+Nivel+Sexo, Grupo de
    demanda+Sexo o Sexo (>= 8 atletas, una toma por atleta, misma era y
    fuente), percentil con 5-7 y nada con < 5. Sin `profile_df` no hay sexo y
    no hay z. La serie propia del atleta nunca produce z.
    """
    zscore_specs = (
        ("SJ_cm", "SJ_Z", False),
        ("CMJ_cm", "CMJ_Z", False),
        ("DJ_cm", "DJ_height_Z", False),
        ("DJ_RSI", "DJ_RSI_Z", False),
        ("DRI", "DRI_Z", False),
        ("DJ_tc_ms", "TC_inv_Z", True),
        ("IMTP_relPF", "IMTP_relPF_Z", False),
        ("Jump_Momentum", "Jump_Momentum_Z", False),
        ("EUR", "EUR_Z", False),
        ("DSI", "DSI_Z", False),
        # "RSI" exportado por Valkyria: solo cohorte propia, nunca literatura.
        ("CMJ_RSI", "CMJ_RSI_Z", False),
        ("CMJ_mRSI", "CMJ_mRSI_Z", False),
        ("CMJ_rel_impulse", "CMJ_rel_impulse_Z", False),
        # Altura por tiempo de vuelo: misma plataforma en todas las eras, asi
        # que su cohorte no se parte por era (eje del radar cuando el CMJ por
        # impulso no es comparable).
        ("CMJ_ft_cm", "CMJ_ft_Z", False),
    )
    # IMTP absoluto (N) ya no tiene z: en radar y cuadrantes va la fuerza
    # relativa bruta (N/kg); la absoluta queda descriptiva en el PDF profe.

    profile_lookup = _profile_lookup(profile_df)
    engine = ReferenceEngine(df, profile_lookup)

    numeric_z_sources = {str(source) for source in Z_SOURCES_WITH_NUMERIC_Z}

    def _apply(
        z_col: str,
        computed_z: pd.Series,
        origins: pd.Series,
        percentiles: pd.Series,
        ranks: pd.Series,
        cohort_sizes: pd.Series,
    ) -> None:
        # Procedencia declarada en el frame que entro, si la trae. Un z solo se
        # conserva cuando viene acompanado de una procedencia numerica
        # explicita: eso distingue un z calculado por una corrida anterior de
        # este mismo resolutor (que hay que respetar, porque quizas se calculo
        # con un profile_df que esta llamada no recibio) de los z que quedaron
        # en el CSV del benchmark sintetico, que no traen columna de origen y
        # por lo tanto se descartan.
        source_col = f"{z_col}_source"
        declared = (
            df[source_col].astype(object).where(df[source_col].notna(), "")
            if source_col in df.columns
            else pd.Series("", index=df.index, dtype=object)
        )
        stored_is_numeric = declared.isin(numeric_z_sources)
        stored = _coalesced_numeric_series(df, z_col)

        fresh_is_numeric = origins.isin(numeric_z_sources)
        # La procedencia fresca gana cuando produce z; si no, se hereda la
        # declarada, y solo si tampoco hay se cae a banda de criterio.
        resolved_origin = origins.where(
            fresh_is_numeric, declared.where(stored_is_numeric, origins)
        )
        allows_z = resolved_origin.isin(numeric_z_sources)

        df[z_col] = (
            computed_z.where(fresh_is_numeric)
            .combine_first(stored.where(stored_is_numeric))
            .where(allows_z)
            .round(2)
        )
        # Cada z viaja con su procedencia para que ninguna superficie mezcle
        # ejes de distinto origen sin declararlo.
        df[source_col] = resolved_origin
        df[f"{z_col}_percentile"] = percentiles.round(1)
        df[f"{z_col}_rank"] = ranks
        df[f"{z_col}_cohort_n"] = cohort_sizes

    rank_source = str(ZSource.COHORT_RANK)
    for metric_col, z_col, invert in zscore_specs:
        resolved = engine.resolve(metric_col, invert=invert)
        _apply(
            z_col,
            resolved["z"],
            resolved["origin"],
            resolved["percentile"],
            resolved["rank"],
            resolved["cohort_n"],
        )
        # Descripcion de la referencia (escalon, era, N, fechas, atletas). Una
        # re-preparacion sin perfil no la borra: se conserva la anterior.
        reference_col = f"{z_col}_reference_source"
        fresh_reference = resolved["reference"].where(
            resolved["origin"].isin(numeric_z_sources | {rank_source}), ""
        )
        if reference_col in df.columns:
            previous = df[reference_col].astype(object).where(df[reference_col].notna(), "")
            fresh_reference = fresh_reference.where(fresh_reference != "", previous)
        df[reference_col] = fresh_reference

    # Backward-compatible aliases used elsewhere in the app/reporting.
    # El alias se rellena desde el canonico y viceversa, pero nunca por encima
    # de una decision de banda de criterio: si no corresponde z, el alias
    # tampoco puede tenerlo (si no, el z viejo entra por la columna espejo).
    for primary_col, alias_col in ZSCORE_ALIAS_GROUPS:
        source_col = f"{primary_col}_source"
        alias_source_col = f"{alias_col}_source"
        # Alias y canonico son la misma medicion escrita de dos formas, asi que
        # la procedencia vale para ambos. Si solo uno la declara, el otro la
        # adopta: sin esto un frame que trae el alias legacy con origen valido
        # perdia el z al no encontrar origen en la columna canonica.
        blank = pd.Series("", index=df.index, dtype=object)
        primary_origin = df[source_col].astype(object) if source_col in df.columns else blank
        alias_origin = df[alias_source_col].astype(object) if alias_source_col in df.columns else blank
        primary_ok = primary_origin.isin(numeric_z_sources)
        alias_ok = alias_origin.isin(numeric_z_sources)
        # El que tenga procedencia numerica se la presta al otro. No alcanza con
        # copiar cuando la columna falta: el canonico casi siempre existe ya
        # resuelto a banda, y en ese caso el alias es el unico que sabe de donde
        # salio el valor.
        resolved_origin = primary_origin.where(primary_ok, alias_origin.where(alias_ok, primary_origin))
        df[source_col] = resolved_origin
        df[alias_source_col] = resolved_origin
        allows_z = (
            df[source_col].isin(numeric_z_sources)
            if source_col in df.columns
            else pd.Series(True, index=df.index)
        )
        primary = _coalesced_numeric_series(df, primary_col, alias_col).round(2).where(allows_z)
        alias = _coalesced_numeric_series(df, alias_col, primary_col).round(2).where(allows_z)
        df[primary_col] = primary
        df[alias_col] = alias
        if source_col in df.columns:
            df[f"{alias_col}_source"] = df[source_col]
    if "DRI_Z" in df.columns:
        df.loc[_numeric_series(df, "DRI").isna(), "DRI_Z"] = np.nan
    return df


def calc_nm_profile(df: pd.DataFrame) -> pd.DataFrame:
    """Populate the legacy EUR-based profile fields.

    ``NM_Profile`` is kept only as a backward-compatible alias based on EUR.
    It should not be used as the global neuromuscular profile; the structured
    profile must come from ``build_neuromuscular_profile_result(...)``.
    """
    if "EUR" not in df.columns:
        return df

    eur_ratio = _normalize_eur_series_to_ratio(df["EUR"])
    conditions = [eur_ratio >= threshold for threshold, _ in EUR_PROFILE_THRESHOLDS]
    labels = [label for _, label in EUR_PROFILE_THRESHOLDS]
    df["EUR"] = eur_ratio
    eur_profile = np.select(conditions, labels, default="Base de Fuerza")
    eur_profile = pd.Series(eur_profile, index=df.index).where(eur_ratio.notna(), "Sin datos")
    df["EUR_Profile"] = eur_profile
    # Legacy alias based only on EUR. Do not use as the main neuromuscular profile.
    df["NM_Profile"] = eur_profile
    return df


def z_source_of(row: pd.Series | dict[str, object], z_col: str) -> str:
    """Procedencia declarada de un z, o banda de criterio si no viaja."""
    row_series = row if isinstance(row, pd.Series) else pd.Series(row or {}, dtype=object)
    declared = str(row_series.get(f"{z_col}_source") or "").strip()
    return declared or str(ZSource.REFERENCE_BAND)


def has_plottable_z(row: pd.Series | dict[str, object], z_col: str) -> bool:
    """True si ese eje tiene un z que se pueda graficar.

    Exige valor numerico y una procedencia que produzca z. Ni la banda de
    criterio ni la posicion en cohorte lo hacen: dibujarlas como 0 haria
    parecer un atleta promedio donde en realidad no hay dato comparable, y
    mapear un percentil a un eje de z seria disfrazar una posicion de distancia.
    """
    row_series = row if isinstance(row, pd.Series) else pd.Series(row or {}, dtype=object)
    value = pd.to_numeric(pd.Series([row_series.get(z_col)]), errors="coerce").iloc[0]
    if pd.isna(value):
        return False
    return z_source_of(row_series, z_col) in {str(source) for source in Z_SOURCES_WITH_NUMERIC_Z}


def build_reference_band_reading(
    row: pd.Series | dict[str, object],
    metric_col: str,
    label: str,
    unit: str = "",
    *,
    digits: int = 1,
) -> dict[str, str]:
    """Lectura de una metrica que no tiene z aplicable.

    Sin poblacion de referencia lo unico honesto es el valor crudo y el motivo
    por el que no hay comparacion. No se inventa una banda cualitativa: seria
    un criterio prestado, que es justo lo que este gate impide.
    """
    row_series = row if isinstance(row, pd.Series) else pd.Series(row or {}, dtype=object)
    value = pd.to_numeric(pd.Series([row_series.get(metric_col)]), errors="coerce").iloc[0]
    return {
        "Variable": label,
        "Valor": "-" if pd.isna(value) else f"{float(value):.{digits}f}",
        "Unidad": unit,
        "Lectura": "Sin poblacion de referencia aplicable",
        "Detalle": "Se muestra el valor medido; para compararlo hace falta perfil completo o mas tomas.",
    }


def _available_radar_axes(row: pd.Series | dict[str, object]) -> tuple[list[tuple[str, str, str, str]], list[str]]:
    """Ejes del radar que tienen un z real y comparable entre si.

    Ademas de exigir que la metrica exista, se exige que su z sea graficable y
    que todos los ejes compartan procedencia. Un radar que mezcla un eje
    calculado contra literatura con otro calculado contra la cohorte propia
    compara escalas distintas sobre el mismo anillo, y la forma resultante
    describe de donde salio cada desvio mas que al atleta.
    """
    row_series = row if isinstance(row, pd.Series) else pd.Series(row)
    has_imtp = pd.notna(row_series.get("IMTP_relPF"))
    has_dj = pd.notna(row_series.get("DJ_cm")) and pd.notna(row_series.get("DJ_RSI"))

    notes: list[str] = []
    if has_dj and has_imtp:
        axes = list(RADAR_FULL_AXES)
    elif has_dj:
        axes = list(RADAR_NO_IMTP_AXES)
        notes.append("IMTP no disponible")
    elif has_imtp:
        axes = list(RADAR_NO_DJ_AXES)
        notes.append("DJ no disponible")
    else:
        axes = list(RADAR_NO_IMTP_AXES[:2])
        notes.append("Perfil parcial")

    axes = _with_cmj_flight_axis(row_series, axes)
    plottable, mode = _radar_plottable_axes(row_series, axes)
    dropped = len(axes) - len(plottable)
    if dropped:
        notes.append(f"{dropped} eje(s) sin poblacion de referencia")
    if mode == RADAR_MODE_PERCENTILE:
        notes.append("percentiles (posición entre pares)")
    return plottable, notes


RADAR_MODE_Z = "z"
RADAR_MODE_PERCENTILE = "percentil"
RADAR_MIN_PERCENTILE_AXES = 3
# Con 1-2 ejes no hay forma que leer: se muestra tabla en vez de radar.
RADAR_MIN_AXES = 3


def _axis_is_usable(row: pd.Series, z_col: str) -> bool:
    return has_plottable_z(row, z_col) or has_plottable_percentile(row, z_col)


def _with_cmj_flight_axis(row: pd.Series, axes: list[tuple[str, str, str, str]]) -> list[tuple[str, str, str, str]]:
    """CMJ por vuelo en lugar del CMJ por impulso cuando este no tiene referencia."""
    result: list[tuple[str, str, str, str]] = []
    for axis in axes:
        if axis[3] == "CMJ_Z" and not _axis_is_usable(row, "CMJ_Z") and _axis_is_usable(row, RADAR_CMJ_FLIGHT_AXIS[3]):
            result.append(RADAR_CMJ_FLIGHT_AXIS)
        else:
            result.append(axis)
    return result


def _axis_reference_key(row: pd.Series, z_col: str) -> tuple[str, str]:
    """(origen, escalon) de un eje: un radar nunca mezcla escalas ni escalones."""
    from modules.reference_engine import parse_reference

    info = parse_reference(row.get(f"{z_col}_reference_source")) or {}
    return z_source_of(row, z_col), str(info.get("level") or "")


def has_plottable_percentile(row: pd.Series | dict[str, object], z_col: str) -> bool:
    row_series = row if isinstance(row, pd.Series) else pd.Series(row or {}, dtype=object)
    value = pd.to_numeric(pd.Series([row_series.get(f"{z_col}_percentile")]), errors="coerce").iloc[0]
    return pd.notna(value) and z_source_of(row_series, z_col) == str(ZSource.COHORT_RANK)


def _radar_plottable_axes(row: pd.Series, axes: list[tuple[str, str, str, str]]) -> tuple[list[tuple[str, str, str, str]], str]:
    """Ejes graficables y modo del radar ("z" o "percentil"), nunca mezclados.

    Se prefiere z. Si no hay ningun eje con z pero si 3 o mas con percentil
    (cohortes de 5-7 atletas), el radar va en percentiles 0-100. Dentro de un
    modo se conserva el (origen, escalon) mas representado.
    """
    z_axes = [axis for axis in axes if has_plottable_z(row, axis[3])]
    mode = RADAR_MODE_Z
    candidates = z_axes
    if not z_axes:
        pct_axes = [axis for axis in axes if has_plottable_percentile(row, axis[3])]
        if len(pct_axes) >= RADAR_MIN_PERCENTILE_AXES:
            candidates, mode = pct_axes, RADAR_MODE_PERCENTILE
    if not candidates:
        return [], RADAR_MODE_Z
    keys = [_axis_reference_key(row, axis[3]) for axis in candidates]
    dominant = max(set(keys), key=keys.count)
    return [axis for axis, key in zip(candidates, keys) if key == dominant], mode


def radar_axis_values(row: pd.Series | dict[str, object]) -> dict[str, object]:
    """Ejes, valores y modo del radar, y la referencia para el pie del grafico."""
    from modules.reference_engine import parse_reference

    row_series = row if isinstance(row, pd.Series) else pd.Series(row or {}, dtype=object)
    axes, notes = _available_radar_axes(row_series)
    _, mode = _radar_plottable_axes(row_series, list(axes)) if axes else ([], RADAR_MODE_Z)
    values: list[float] = []
    references: list[dict[str, object]] = []
    for axis in axes:
        if mode == RADAR_MODE_PERCENTILE:
            values.append(float(pd.to_numeric(pd.Series([row_series.get(f"{axis[3]}_percentile")])).iloc[0]))
        else:
            values.append(float(resolve_zscore(row_series, axis[3])))
        info = parse_reference(row_series.get(f"{axis[3]}_reference_source"))
        if info:
            references.append(info)
    return {
        "axes": list(axes),
        "values": values,
        "mode": mode,
        "notes": notes,
        "references": references,
        "drawable": len(axes) >= RADAR_MIN_AXES,
    }


UNCLASSIFIED_PROFILE_CODES = frozenset({"", "UNCLASSIFIED", "NONE"})
UNCLASSIFIED_NO_SJ_TEXT = "Patrón sin clasificar: falta SJ para calcular el EUR"


def unclassified_profile_label(
    profile_code: object,
    profile_label: object,
    row: pd.Series | dict[str, object] | None,
) -> str:
    """Rotulo del perfil cuando el clasificador no encontro patron.

    Con z de referencia y sin EUR (falta el SJ), "Sin patrón definido"
    sugiere que el atleta no tiene patron; en realidad falta la variable que
    lo separa (EUR = CMJ/SJ). Ahi se dice que falta. Con EUR, o sin z, el
    rotulo no cambia.
    """
    label = str(profile_label or "").strip()
    if str(profile_code or "").strip().upper() not in UNCLASSIFIED_PROFILE_CODES or row is None:
        return label
    row_series = row if isinstance(row, pd.Series) else pd.Series(row or {}, dtype=object)
    if not radar_axis_values(row_series)["axes"]:
        return label
    eur = _coalesced_numeric_value(row_series, "EUR")
    sj = _coalesced_numeric_value(row_series, "SJ_cm")
    if eur is None and sj is None:
        return UNCLASSIFIED_NO_SJ_TEXT
    return label


def radar_is_drawable(row: pd.Series | dict[str, object] | None) -> bool:
    if row is None:
        return False
    return bool(radar_axis_values(row)["drawable"])


def radar_fallback_rows(row: pd.Series | dict[str, object] | None) -> list[dict[str, str]]:
    """Tabla de los ejes con referencia cuando son menos de 3 (no hay radar).

    Columnas: Variable, Valor, Comparacion (z con intervalo o percentil) y
    Referencia (escalon, era, N).
    """
    from modules.measurement_eras import era_label
    from modules.reference_engine import format_z_with_interval, level_label, parse_reference

    if row is None:
        return []
    row_series = row if isinstance(row, pd.Series) else pd.Series(row or {}, dtype=object)
    payload = radar_axis_values(row_series)
    rows: list[dict[str, str]] = []
    for (label, value_col, unit, z_col), value in zip(payload["axes"], payload["values"]):
        raw = pd.to_numeric(pd.Series([row_series.get(value_col)]), errors="coerce").iloc[0]
        digits = 2 if unit in {"m/s", ""} else 1
        value_text = "-" if pd.isna(raw) else f"{float(raw):.{digits}f} {unit}".strip()
        info = parse_reference(row_series.get(f"{z_col}_reference_source")) or {}
        n = info.get("size") or row_series.get(f"{z_col}_cohort_n")
        if payload["mode"] == RADAR_MODE_PERCENTILE:
            comparison = f"percentil {float(value):.0f}, n={n}"
        else:
            comparison = format_z_with_interval(value, n)
        reference = (
            f"{level_label(info.get('level'))}, era {era_label(info.get('era'))}, {info.get('size')} atletas"
            if info
            else "-"
        )
        rows.append({"Variable": label, "Valor": value_text, "Comparación": comparison, "Referencia": reference})
    return rows


def radar_reference_caption(row: pd.Series | dict[str, object]) -> str:
    """Pie del radar del PDF profe: escalon, era(s), N atletas y fechas."""
    from modules.measurement_eras import era_label
    from modules.reference_engine import NO_GROUP_TEXT, level_label

    payload = radar_axis_values(row)
    references = payload["references"]
    if not payload["axes"] or not references:
        return f"Referencia: {NO_GROUP_TEXT}."
    level = level_label(references[0]["level"])
    eras = sorted({era_label(info["era"]) for info in references})
    sizes = sorted({int(info["size"]) for info in references})
    size_text = str(sizes[0]) if len(sizes) == 1 else f"{sizes[0]}-{sizes[-1]}"
    def _as_date(text: object) -> pd.Timestamp:
        return pd.to_datetime(text, format="%d/%m/%Y", errors="coerce")
    starts = [_as_date(info["date_min"]) for info in references if info.get("date_min")]
    ends = [_as_date(info["date_max"]) for info in references if info.get("date_max")]
    starts = [d for d in starts if pd.notna(d)]
    ends = [d for d in ends if pd.notna(d)]
    dates = f", tomas de {min(starts):%d/%m/%Y} a {max(ends):%d/%m/%Y}" if starts and ends else ""
    mode = " (percentiles: posición entre pares)" if payload["mode"] == RADAR_MODE_PERCENTILE else ""
    return f"Referencia: {level}, era {' / '.join(eras)}, {size_text} atletas{dates}{mode}."


def radar_reference_athletes(row: pd.Series | dict[str, object]) -> list[str]:
    """Atletas que forman la referencia del radar (anexo del PDF profe)."""
    names: set[str] = set()
    for info in radar_axis_values(row)["references"]:
        names.update(info.get("athletes") or [])
    return sorted(names)


def build_jump_flag_rows(row: pd.Series | dict[str, object]) -> list[dict[str, str]]:
    row_series = row if isinstance(row, pd.Series) else pd.Series(row)
    flags: list[dict[str, str]] = []

    eur = pd.to_numeric(pd.Series([row_series.get("EUR")]), errors="coerce").iloc[0]
    if pd.notna(eur):
        if eur >= 1.10:
            flags.append({"level": "green", "text": "EUR alto: revisar junto con SJ y CMJ"})
        elif eur >= 1.00:
            flags.append({"level": "yellow", "text": "EUR intermedio: leer junto con SJ y CMJ"})
        else:
            flags.append({"level": "red", "text": "EUR bajo: posible bajo aporte del contramovimiento; validar tecnica y fatiga"})

    # DSI no es una metrica de calidad sino un indicador de direccion de
    # entrenamiento (Sheppard et al.; Comfort et al.). Un DSI alto no es "bueno":
    # señala que la fuerza maxima queda corta respecto a la expresion balistica.
    # Un DSI bajo tampoco es "malo": señala superavit de fuerza con deficit
    # balistico. Antes se pintaba verde el alto y rojo el bajo, lo que invertia
    # la recomendacion practica. Ahora se muestra en gris con la lectura.
    dsi = pd.to_numeric(pd.Series([row_series.get("DSI")]), errors="coerce").iloc[0]
    if pd.notna(dsi):
        if dsi >= 0.80:
            flags.append({
                "level": "gray",
                "text": "DSI alto: buena expresion balistica relativa; priorizar fuerza maxima",
            })
        elif dsi >= 0.60:
            flags.append({
                "level": "gray",
                "text": "DSI intermedio: fuerza y expresion balistica equilibradas",
            })
        else:
            flags.append({
                "level": "gray",
                "text": "DSI bajo: superavit de fuerza con deficit balistico; priorizar trabajo balistico/potencia",
            })

    quality_label = imtp_quality_label(row_series)
    if quality_label:
        flags.append({"level": "red", "text": f"IMTP: {quality_label}"})

    platform_bw_label = platform_body_weight_label(row_series)
    if platform_bw_label:
        flags.append({"level": "red", "text": f"Peso de plataforma inválido: {platform_bw_label}"})

    height_label = jump_height_consistency_label(row_series)
    if height_label:
        flags.append({"level": "red", "text": height_label})

    imputed_bw_label = imputed_body_weight_label(row_series)
    if imputed_bw_label:
        flags.append({"level": "yellow", "text": imputed_bw_label})

    return flags


def _pattern_matches(row: pd.Series) -> list[str]:
    sj_z = resolve_zscore(row, "SJ_Z")
    dj_rsi_z = resolve_zscore(row, "DJ_RSI_Z")
    eur = pd.to_numeric(pd.Series([row.get("EUR")]), errors="coerce").iloc[0]

    patterns: list[str] = []
    if pd.notna(sj_z) and pd.notna(dj_rsi_z) and sj_z > PATTERN_SIGNAL_BAND and dj_rsi_z < -PATTERN_SIGNAL_BAND:
        patterns.append("A")
    if pd.notna(sj_z) and pd.notna(dj_rsi_z) and sj_z < -PATTERN_SIGNAL_BAND and dj_rsi_z > PATTERN_SIGNAL_BAND:
        patterns.append("B")
    # C (IMTP bajo con CMJ conservado) y D (todo el radar bajo) ya no se
    # detectan: los cubre el mapa del gimnasio (C ~ "Explosivo - falta
    # fuerza", D ~ "Base"). A, B y E son el "Perfil de reactividad".
    if pd.notna(eur) and eur < 1.00:
        patterns.append("E")
    return patterns


def _pattern_text(row: pd.Series, pattern_code: str, field: str) -> str:
    payload = PATTERN_LIBRARY.get(pattern_code, {})
    if pattern_code != "E" or field != "bio":
        return str(payload.get(field, "")).strip()

    dj_rsi_z = resolve_zscore(row, "DJ_RSI_Z")
    sj_z = resolve_zscore(row, "SJ_Z")
    if dj_rsi_z is not None and dj_rsi_z > PATTERN_SIGNAL_BAND:
        return str(payload.get("bio_dj_rsi_high") or payload.get("bio", "")).strip()
    if sj_z is not None and sj_z > PATTERN_SIGNAL_BAND:
        return str(payload.get("bio_sj_high") or payload.get("bio", "")).strip()
    return str(payload.get("bio", "")).strip()


def _merge_unique_texts(values: list[str]) -> str:
    return " ".join(dict.fromkeys(value.strip() for value in values if str(value or "").strip()))


def _composite_metric_display_spec(
    row_series: pd.Series,
    value_col: str,
    unit: str,
    z_col: str,
    digits: int,
) -> dict[str, object]:
    display_value_col = value_col
    display_unit = unit
    display_z_col = z_col
    display_digits = digits
    display_label: str | None = None
    if value_col == "CMJ_cm" and not _axis_is_usable(row_series, "CMJ_Z") and _axis_is_usable(
        row_series, RADAR_CMJ_FLIGHT_AXIS[3]
    ):
        # Mismo criterio que el radar: sin referencia por impulso (era), el
        # CMJ se lee por tiempo de vuelo, rotulado como tal.
        display_label, display_value_col, display_unit, display_z_col = RADAR_CMJ_FLIGHT_AXIS
    if value_col == "IMTP_relPF":
        relpf_value = pd.to_numeric(pd.Series([row_series.get("IMTP_relPF")]), errors="coerce").iloc[0]
        imtp_value = pd.to_numeric(pd.Series([row_series.get("IMTP_N")]), errors="coerce").iloc[0]
        if pd.isna(relpf_value) and pd.notna(imtp_value):
            display_value_col = "IMTP_N"
            display_unit = "N"
            display_z_col = "IMTP_N_Z"
            display_digits = 0
    return {
        "value_col": display_value_col,
        "unit": display_unit,
        "z_col": display_z_col,
        "digits": display_digits,
        "label": display_label,
    }


def _build_pattern_evidence(row: pd.Series, patterns: list[str]) -> list[str]:
    evidence: list[str] = []
    if "A" in patterns:
        evidence.extend(["SJ_Z alto", "DJ_RSI_Z bajo"])
    if "B" in patterns:
        evidence.extend(["SJ_Z bajo", "DJ_RSI_Z alto"])
    if "C" in patterns:
        evidence.extend(["IMTP_relPF_Z bajo", "CMJ_Z conservado"])
    if "D" in patterns:
        evidence.append("todos los z-scores renderizables del radar por debajo de -0.5")
    if "E" in patterns:
        if _coalesced_numeric_value(row, "EUR") is not None and float(_coalesced_numeric_value(row, "EUR")) < 1.0:
            evidence.append("EUR bajo")
        cmj = _coalesced_numeric_value(row, "CMJ_cm")
        sj = _coalesced_numeric_value(row, "SJ_cm")
        if cmj is not None and sj is not None and cmj < sj:
            evidence.append("CMJ menor que SJ")
    return list(dict.fromkeys(evidence))


def _append_unique_text(base_text: object, extra_text: object) -> str:
    base = str(base_text or "").strip()
    extra = str(extra_text or "").strip()
    if not extra:
        return base
    if not base:
        return extra
    if extra in base:
        return base
    return f"{base} {extra}".strip()


def _replace_text_tokens(text: object, replacements: dict[str, str]) -> str:
    updated = str(text or "")
    for source, target in replacements.items():
        updated = updated.replace(source, target)
    return updated.strip()


def _is_near_threshold(value: object, *, threshold: float = 0.5, margin: float = 0.1) -> bool:
    numeric = pd.to_numeric(pd.Series([value]), errors="coerce").iloc[0]
    if pd.isna(numeric):
        return False
    return abs(abs(float(numeric)) - threshold) <= margin


def _pattern_has_near_threshold_evidence(row: pd.Series, patterns: list[str]) -> bool:
    sj_z = resolve_zscore(row, "SJ_Z")
    dj_rsi_z = resolve_zscore(row, "DJ_RSI_Z")
    cmj_z = resolve_zscore(row, "CMJ_Z")
    imtp_relpf_z = resolve_zscore(row, "IMTP_relPF_Z")
    eur = _coalesced_numeric_value(row, "EUR")

    if "A" in patterns and (_is_near_threshold(sj_z) or _is_near_threshold(dj_rsi_z)):
        return True
    if "B" in patterns and (_is_near_threshold(sj_z) or _is_near_threshold(dj_rsi_z)):
        return True
    if "C" in patterns and (
        _is_near_threshold(imtp_relpf_z) or (cmj_z is not None and abs(float(cmj_z) - (-0.5)) <= 0.1)
    ):
        return True
    if "E" in patterns and eur is not None and abs(float(eur) - 1.0) <= 0.03:
        return True
    return False


def _profile_has_partial_battery(flags: list[str]) -> bool:
    flag_set = set(flags)
    return "missing_imtp" in flag_set or "missing_dj" in flag_set


def _profile_confidence_from_context(
    *,
    patterns: list[str],
    flags: list[str],
    profile_source: str,
) -> str:
    flag_set = set(flags)
    if "insufficient_pattern_evidence" in flag_set or "cmj_lower_than_sj" in flag_set or "E" in patterns:
        return "low"
    if "D" in patterns and "partial_battery_caution" in flag_set:
        return "low"
    if {"missing_imtp", "missing_dj"}.issubset(flag_set):
        return "low"
    if "near_threshold_evidence" in flag_set:
        return "moderate"
    if "partial_battery_caution" in flag_set:
        return "moderate"
    if profile_source in {"composite_snapshot", "unknown"}:
        return "moderate"
    if "composite_profile_caution" in flag_set:
        return "moderate"
    return "high"


def _apply_pattern_claim_guards(
    result: dict[str, object],
    row_series: pd.Series,
    *,
    patterns: list[str],
    flags: list[str],
) -> None:
    flag_set = set(flags)
    has_imtp_reference = "missing_imtp" not in flag_set
    has_dj_complete = "missing_dj" not in flag_set
    partial_battery = "partial_battery_caution" in flag_set

    if "A" in patterns and not has_imtp_reference:
        caution_common = "Sin una referencia IMTP comparable, no conviene cerrar conclusiones sobre la base de fuerza."
        caution_client = "Sin una referencia extra de fuerza, conviene tomar esta lectura como parcial."
        result["phys"] = _append_unique_text(result.get("phys"), caution_common)
        result["bio"] = _append_unique_text(result.get("bio"), caution_common)
        result["summary_athlete"] = _append_unique_text(result.get("summary_athlete"), caution_common)
        result["summary_client"] = _append_unique_text(result.get("summary_client"), caution_client)
        result["summary_professional"] = _append_unique_text(result.get("summary_professional"), caution_common)

    if "B" in patterns:
        dj_context = "Esta senal conviene validarla con altura de DJ, tiempo de contacto y DRI antes de cerrarla como fortaleza reactiva."
        if not has_dj_complete:
            result["bio"] = _append_unique_text(result.get("bio"), dj_context)
        result["summary_professional"] = _append_unique_text(result.get("summary_professional"), dj_context)
        if not has_imtp_reference:
            caution_common = "Sin una referencia IMTP comparable, no conviene cerrar conclusiones sobre la base de fuerza."
            caution_client = "Sin una referencia extra de fuerza, conviene tomar esta lectura como parcial."
            result["phys"] = _append_unique_text(result.get("phys"), caution_common)
            result["summary_athlete"] = _append_unique_text(result.get("summary_athlete"), caution_common)
            result["summary_client"] = _append_unique_text(result.get("summary_client"), caution_client)
            result["summary_professional"] = _append_unique_text(result.get("summary_professional"), caution_common)

    if "C" in patterns and _coalesced_numeric_value(row_series, "DSI") is None:
        replacements = {"DSI probablemente elevado.": ""}
        for field in ("phys", "bio", "summary_short", "summary_athlete", "summary_client", "summary_professional"):
            result[field] = _replace_text_tokens(result.get(field), replacements)

    if "D" in patterns and partial_battery:
        caution_common = "La batería actual es parcial y la interpretación queda limitada a las variables disponibles."
        caution_client = "Como faltan partes de la evaluacion, esta lectura queda limitada a los datos disponibles."
        # Una sola vez en las lecturas del profe: fisiologica y biomecanica van
        # una debajo de la otra (la biomecanica del patron D ya habla de la
        # bateria completa).
        for field in ("phys", "summary_short", "summary_athlete", "summary_professional", "train"):
            result[field] = _append_unique_text(result.get(field), caution_common)
        result["summary_client"] = _append_unique_text(result.get("summary_client"), caution_client)

    if "E" in patterns and len(patterns) > 1:
        caution_prof = "Aunque aparezcan otras senales del perfil, la cautela por CMJ < SJ debe preservarse antes de cambiar prioridades."
        caution_client = "Antes de sacar conclusiones mas fuertes, conviene confirmar primero la senal de CMJ frente a SJ."
        result["summary_professional"] = _append_unique_text(result.get("summary_professional"), caution_prof)
        result["summary_client"] = _append_unique_text(result.get("summary_client"), caution_client)
        result["summary_athlete"] = _append_unique_text(result.get("summary_athlete"), caution_prof)


IMTP_ERA_FIELD = "IMTP__era"


def _row_era(row: pd.Series | dict[str, object]) -> str:
    row_series = row if isinstance(row, pd.Series) else pd.Series(row or {}, dtype=object)
    source = row_series.get("Source")
    kwargs = {} if source is None or (isinstance(source, float) and math.isnan(source)) else {"source": source}
    return resolve_era(row_series.get("Device"), row_series.get("Date"), **kwargs)


def _default_neuromuscular_result() -> dict[str, object]:
    return {
        "profile_code": "UNCLASSIFIED",
        "profile_label": "Sin patron dominante",
        "eur_profile": "Sin datos",
        "nm_profile_legacy": "Sin datos",
        "confidence": "low",
        "profile_source": "unknown",
        "profile_source_label": PROFILE_SOURCE_CONFIG["unknown"]["label"],
        "profile_source_note": PROFILE_SOURCE_CONFIG["unknown"]["note"],
        "profile_source_dates": {},
        "profile_source_is_composite": PROFILE_SOURCE_CONFIG["unknown"]["is_composite"],
        "phys": "La informacion disponible no alcanza para clasificar un perfil neuromuscular estable.",
        "bio": "No aparece un patron biomecanico dominante suficiente con los datos disponibles; conviene leerlo junto con tecnica y contexto del test.",
        "train": "Conviene repetir o completar la batería antes de sacar conclusiones fuertes; sostener el plan solo si carga y contexto lo respaldan.",
        "summary_short": "La informacion disponible no alcanza para clasificar un patron estable.",
        "summary_athlete": "Hoy la foto neuromuscular no alcanza para cerrar un patron estable; conviene completar o repetir mediciones antes de cambiar demasiado el foco.",
        "summary_client": "Con la informacion disponible no conviene sacar conclusiones fuertes; hace falta completar o repetir mediciones clave.",
        "summary_professional": "La evidencia disponible no alcanza para clasificar un patron dominante estable; conviene completar variables clave y releer el contexto del test.",
        "metrics": {},
        "flags": [],
        "evidence": [],
        "kpi_to_track": [],
        "staleness": {"is_stale": False, "weeks": None, "oldest_date": None, "label": None},
        "staleness_label": None,
    }


def build_neuromuscular_profile_result(
    row,
    reference_df: pd.DataFrame | None = None,
    context: dict[str, object] | None = None,
) -> dict[str, object]:
    """Return a structured neuromuscular interpretation for a single row.

    The current implementation keeps the existing A/B/C/D/E pattern rules and
    output semantics stable. ``reference_df`` and ``context`` are reserved for
    future extensions and are accepted for compatibility with the planned API.
    """

    del reference_df

    row_series = row if isinstance(row, pd.Series) else pd.Series(row or {}, dtype=object)
    result = _default_neuromuscular_result()
    result["eur_profile"] = _eur_profile_from_row(row_series)
    result["nm_profile_legacy"] = str(row_series.get("NM_Profile") or result["eur_profile"] or "Sin datos").strip() or "Sin datos"
    row_date_display = _format_profile_source_date(row_series.get("Date"))

    metrics: dict[str, dict[str, object]] = {}
    for label, value_col, unit, z_col, digits in COMPOSITE_PROFILE_METRICS:
        display_spec = _composite_metric_display_spec(row_series, value_col, unit, z_col, digits)
        label = str(display_spec.get("label") or label)
        display_value_col = str(display_spec["value_col"])
        display_z_col = str(display_spec["z_col"])
        value = _coalesced_numeric_value(row_series, display_value_col)
        z_value = resolve_zscore(row_series, display_z_col)
        source_date = (
            row_series.get(f"{display_value_col}__source_date")
            or row_series.get(f"{value_col}__source_date")
            or row_date_display
            or "-"
        )
        metrics[value_col] = {
            "label": label,
            "value": value,
            "unit": str(display_spec["unit"]),
            "z_score": z_value,
            "direction": COMPOSITE_PROFILE_DIRECTIONS.get(display_value_col, "higher_is_better"),
            "semaphore": semaphore_label(z_value),
            "value_col": display_value_col,
            "z_col": display_z_col,
            "z_aliases": list(_zscore_aliases(display_z_col)),
            "source_date": source_date,
            "available": value is not None,
        }
    result["metrics"] = metrics

    flags: list[str] = []
    imtp_value = _coalesced_numeric_value(row_series, "IMTP_relPF", "IMTP_N")
    imtp_z = resolve_zscore(row_series, "IMTP_relPF_Z")
    if imtp_z is None:
        imtp_z = _coalesced_numeric_value(row_series, "IMTP_N_Z")
    if imtp_value is None or imtp_z is None:
        flags.append("missing_imtp")
    if imtp_value is not None and imtp_z is None:
        flags.append("imtp_reference_missing")
    # Era de la ultima IMTP: decide el texto del foco (protocolo actual o anterior).
    result["imtp_era"] = (
        (str(row_series.get(IMTP_ERA_FIELD) or "").strip() or _row_era(row_series)) if imtp_value is not None else None
    )

    dj_required = (
        _coalesced_numeric_value(row_series, "DJ_RSI"),
        _coalesced_numeric_value(row_series, "DJ_tc_ms"),
        _coalesced_numeric_value(row_series, "DJ_cm"),
    )
    if any(value is None for value in dj_required):
        flags.append("missing_dj")

    eur = _coalesced_numeric_value(row_series, "EUR")
    cmj = _coalesced_numeric_value(row_series, "CMJ_cm")
    sj = _coalesced_numeric_value(row_series, "SJ_cm")
    if (eur is not None and eur < 1.00) or (cmj is not None and sj is not None and cmj < sj):
        flags.append("cmj_lower_than_sj")

    patterns = _pattern_matches(row_series)
    if not patterns:
        flags.append("insufficient_pattern_evidence")
    if _profile_has_partial_battery(flags):
        flags.append("partial_battery_caution")
    if _pattern_has_near_threshold_evidence(row_series, patterns):
        flags.append("near_threshold_evidence")
        flags.append("near_threshold")

    profile_source_dates = _profile_source_dates_from_row(row_series)
    profile_source = _infer_profile_source(
        row_series,
        context=context,
        profile_source_dates=profile_source_dates,
    )
    source_meta = PROFILE_SOURCE_CONFIG.get(profile_source, PROFILE_SOURCE_CONFIG["unknown"])
    result["profile_source"] = profile_source
    result["profile_source_label"] = str(source_meta["label"])
    result["profile_source_note"] = str(source_meta["note"])
    result["profile_source_dates"] = profile_source_dates
    result["profile_source_is_composite"] = bool(source_meta["is_composite"])
    if result["profile_source_is_composite"]:
        flags.append("composite_profile_caution")

    result["flags"] = list(dict.fromkeys(flags))
    result["evidence"] = _build_pattern_evidence(row_series, patterns)

    if patterns:
        payloads = [PATTERN_LIBRARY[code] for code in patterns if code in PATTERN_LIBRARY]
        result["profile_code"] = "+".join(patterns)
        result["profile_label"] = " + ".join(
            dict.fromkeys(str(payload.get("label", f"Patrón {code}")).strip() for code, payload in zip(patterns, payloads))
        )
        result["phys"] = _merge_unique_texts([str(payload.get("phys", "")).strip() for payload in payloads])
        result["bio"] = _merge_unique_texts([_pattern_text(row_series, code, "bio") for code in patterns])
        result["train"] = _merge_unique_texts([str(payload.get("train", "")).strip() for payload in payloads])
        result["summary_short"] = _merge_unique_texts([str(payload.get("summary_short", "")).strip() for payload in payloads])
        result["summary_athlete"] = _merge_unique_texts([str(payload.get("summary_athlete", "")).strip() for payload in payloads])
        result["summary_client"] = _merge_unique_texts([str(payload.get("summary_client", "")).strip() for payload in payloads])
        result["summary_professional"] = _merge_unique_texts(
            [str(payload.get("summary_professional", "")).strip() for payload in payloads]
        )
        result["kpi_to_track"] = list(
            dict.fromkeys(
                metric
                for payload in payloads
                for metric in payload.get("kpi_to_track", [])
                if str(metric).strip()
            )
        )
        _apply_pattern_claim_guards(
            result,
            row_series,
            patterns=patterns,
            flags=result["flags"],
        )

    if "missing_imtp" in result["flags"]:
        result["kpi_to_track"] = list(dict.fromkeys([*result["kpi_to_track"], "IMTP_relPF"]))
    if "missing_dj" in result["flags"]:
        result["kpi_to_track"] = list(dict.fromkeys([*result["kpi_to_track"], "DJ_cm", "DJ_RSI", "DJ_tc_ms"]))
    if not result["kpi_to_track"]:
        result["kpi_to_track"] = ["CMJ_cm", "SJ_cm", "EUR", "DJ_RSI", "IMTP_relPF"]

    result["confidence"] = _profile_confidence_from_context(
        patterns=patterns,
        flags=result["flags"],
        profile_source=profile_source,
    )

    # Antiguedad: la medicion mas vieja que sostiene el perfil limita la
    # confianza. > 12 semanas baja un nivel y se rotula en todas las vistas.
    staleness_dates = list(profile_source_dates.values()) or [row_series.get("Date")]
    staleness = evaluation_staleness(
        staleness_dates,
        (context or {}).get("reference_date"),
    )
    result["staleness"] = staleness
    result["staleness_label"] = staleness.get("label")
    if staleness.get("is_stale"):
        result["flags"] = list(dict.fromkeys([*result["flags"], "stale_evaluation"]))
        result["confidence"] = downgrade_confidence(str(result["confidence"]))
        stale_text = f"{staleness['label']}: la lectura puede no reflejar el estado actual; conviene re-evaluar."
        result["profile_source_note"] = _append_unique_text(f"{staleness['label']}.", result.get("profile_source_note"))
        for field in ("summary_professional", "summary_athlete", "summary_client"):
            result[field] = _append_unique_text(result.get(field), stale_text)

    return result


_DASHBOARD_CONFIDENCE_LABELS = {
    "high": "alta",
    "moderate": "moderada",
    "low": "baja",
}

_DASHBOARD_STRUCTURED_FLAG_MAP = {
    "missing_imtp": {"level": "gray", "text": "Referencia IMTP incompleta"},
    "imtp_reference_missing": {"level": "gray", "text": "IMTP sin referencia comparable"},
    "missing_dj": {"level": "gray", "text": "DJ pendiente"},
    "cmj_lower_than_sj": {"level": "red", "text": "CMJ < SJ"},
    "insufficient_pattern_evidence": {"level": "yellow", "text": "Perfil parcial"},
    "partial_battery_caution": {"level": "yellow", "text": "Bateria parcial"},
    "composite_profile_caution": {"level": "yellow", "text": "Perfil compuesto"},
    "near_threshold_evidence": {"level": "yellow", "text": "Senal cerca del umbral"},
}


def _dashboard_profile_metric_value(profile_payload: dict[str, object]) -> str:
    profile_code = str(profile_payload.get("profile_code") or "").strip()
    if not profile_code or profile_code == "UNCLASSIFIED":
        return "Sin patron"
    return f"Patrón {profile_code}"


def _dashboard_signal_summary(row_series: pd.Series) -> tuple[list[str], list[str]]:
    axes, _ = _available_radar_axes(row_series)
    high_values: list[str] = []
    low_values: list[str] = []

    for label, _, _, z_col in axes:
        z_value = _coalesced_numeric_value(row_series, z_col, *_zscore_aliases(z_col))
        if z_value is None:
            continue
        if z_value > 0.5:
            high_values.append(f"{label} ({z_value:+.2f})")
        elif z_value < -0.5:
            low_values.append(f"{label} ({z_value:+.2f})")

    return high_values, low_values


def _dashboard_structured_flag_rows(profile_payload: dict[str, object]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    profile_value = _dashboard_profile_metric_value(profile_payload)
    confidence = str(profile_payload.get("confidence") or "low").strip().lower()
    rows.append(
        {
            "level": {"high": "green", "moderate": "yellow"}.get(confidence, "gray"),
            "text": f"Perfil: {profile_value}",
        }
    )

    for flag in profile_payload.get("flags", []):
        flag_key = str(flag).strip()
        if flag_key == "insufficient_pattern_evidence" and profile_payload.get("profile_code") != "UNCLASSIFIED":
            continue
        if flag_key == "stale_evaluation":
            rows.append({"level": "yellow", "text": str(profile_payload.get("staleness_label") or "Evaluación desactualizada")})
            continue
        mapped = _DASHBOARD_STRUCTURED_FLAG_MAP.get(flag_key)
        if mapped:
            rows.append(dict(mapped))

    deduped: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for row in rows:
        key = (str(row.get("level") or ""), str(row.get("text") or ""))
        if key in seen:
            continue
        seen.add(key)
        deduped.append(row)
    return deduped


def build_dashboard_neuromuscular_payload(
    row,
    reference_df: pd.DataFrame | None = None,
    context: dict[str, object] | None = None,
) -> dict[str, object]:
    row_series = row if isinstance(row, pd.Series) else pd.Series(row or {}, dtype=object)
    core_context = dict(context or {})
    core_context.setdefault("audience", "dashboard")

    try:
        profile_payload = build_neuromuscular_profile_result(
            row_series,
            reference_df=reference_df,
            context=core_context,
        )
        core_available = isinstance(profile_payload, dict)
    except Exception:
        profile_payload = {}
        core_available = False

    if not core_available:
        return {
            "source": "legacy_fallback",
            "profile_code": "UNCLASSIFIED",
            "profile_label": "Sin patrón definido",
            "eur_profile": _eur_profile_from_row(row_series),
            "nm_profile_legacy": str(row_series.get("NM_Profile") or _eur_profile_from_row(row_series) or "Sin datos").strip() or "Sin datos",
            "confidence": "low",
            "confidence_label": _DASHBOARD_CONFIDENCE_LABELS["low"],
            "profile_source": "unknown",
            "profile_source_label": PROFILE_SOURCE_CONFIG["unknown"]["label"],
            "profile_source_note": PROFILE_SOURCE_CONFIG["unknown"]["note"],
            "profile_source_dates": {},
            "profile_source_is_composite": PROFILE_SOURCE_CONFIG["unknown"]["is_composite"],
            "summary_short": "Sin patron dominante con las reglas actuales.",
            "phys": "",
            "bio": "",
            "train": "",
            "metrics": {},
            "flags": [],
            "evidence": [],
            "kpi_to_track": [],
            "profile_metric_value": "Sin patron",
            "flag_rows": build_jump_flag_rows(row_series),
            "feedback_lines": build_jump_feedback_lines(row_series),
        }

    high_values, low_values = _dashboard_signal_summary(row_series)
    confidence = str(profile_payload.get("confidence") or "low").strip().lower()
    payload = dict(profile_payload)
    profile_label = str(payload.get("profile_label") or "").strip()
    profile_code = str(payload.get("profile_code") or "").strip().upper()
    if profile_code in {"", "UNCLASSIFIED", "NONE"} and "sin patron" in profile_label.casefold():
        payload["profile_label"] = "Sin patrón definido"
    payload["source"] = "core"
    payload["confidence_label"] = _DASHBOARD_CONFIDENCE_LABELS.get(confidence, _DASHBOARD_CONFIDENCE_LABELS["low"])
    payload["profile_metric_value"] = _dashboard_profile_metric_value(profile_payload)
    payload["flag_rows"] = [*build_jump_flag_rows(row_series), *_dashboard_structured_flag_rows(profile_payload)]
    payload["feedback_lines"] = [
        f"Perfil: {profile_payload.get('profile_label', 'Sin patron dominante')} (confianza {payload['confidence_label']})",
        f"Alto: {', '.join(high_values) if high_values else 'sin variables > 0.5.'}",
        f"Bajo: {', '.join(low_values) if low_values else 'sin variables < -0.5.'}",
        f"Fisiologico: {str(profile_payload.get('phys') or '').strip()}",
        f"Biomecanico: {str(profile_payload.get('bio') or '').strip()}",
        f"Proximo bloque: {str(profile_payload.get('train') or '').strip()}",
    ]
    return payload


def build_jump_feedback_lines(row: pd.Series | dict[str, object]) -> list[str]:
    row_series = row if isinstance(row, pd.Series) else pd.Series(row)
    axes, _ = _available_radar_axes(row_series)
    high_values: list[str] = []
    low_values: list[str] = []

    for label, _, _, z_col in axes:
        z_value = resolve_zscore(row_series, z_col)
        if z_value is None or pd.isna(z_value):
            continue
        if z_value > 0.5:
            high_values.append(f"{label} ({z_value:+.2f})")
        elif z_value < -0.5:
            low_values.append(f"{label} ({z_value:+.2f})")

    patterns = _pattern_matches(row_series)
    pattern_keys = [key for key in patterns if key in {"A", "B", "C", "D"}]

    if not high_values and not low_values:
        if "E" in patterns:
            biomecanico = (
                "CMJ < SJ: el contramovimiento no esta aportando impulso adicional util en este test. "
                "Revisar tecnica, fatiga acumulada o limitacion especifica del SSC lento."
            )
        else:
            biomecanico = "No aparece un patrón biomecánico dominante con los datos disponibles; conviene completar batería y contexto."

        lines = [
            "Alto: sin variables > 0.5.",
            "Bajo: sin variables < -0.5.",
            "Fisiologico: La informacion disponible no muestra una senal dominante suficiente para cerrar un perfil estable.",
            f"Biomecanico: {biomecanico}",
            "Proximo bloque: Evitar cambios fuertes solo por este perfil aislado; repetir o completar mediciones si hace falta.",
        ]
        if "E" in patterns:
            lines.append(PATTERN_LIBRARY["E"]["note"])
        return lines

    phys_parts: list[str] = []
    bio_parts: list[str] = []
    train_parts: list[str] = []
    for key in pattern_keys:
        payload = PATTERN_LIBRARY[key]
        if payload["phys"] not in phys_parts:
            phys_parts.append(payload["phys"])
        if payload["bio"] not in bio_parts:
            bio_parts.append(payload["bio"])
        if payload["train"] not in train_parts:
            train_parts.append(payload["train"])

    if not phys_parts:
        texto_alto = (
            f"Mayor expresion en {', '.join(high_values)}"
            if high_values
            else "Sin variables con expresion alta marcada"
        )
        texto_bajo = (
            f"menor expresion en {', '.join(low_values)}"
            if low_values
            else "sin deficits marcados en el resto de variables"
        )
        phys_parts.append(f"{texto_alto}; {texto_bajo}.")
    if not bio_parts:
        if "E" in patterns and any(value.startswith("DJ RSI") for value in high_values):
            bio_parts.append(PATTERN_LIBRARY["E"]["bio_dj_rsi_high"])
        elif "E" in patterns and any(value.startswith("SJ") for value in high_values):
            bio_parts.append(PATTERN_LIBRARY["E"]["bio_sj_high"])
        else:
            bio_parts.append(
                "La mecanica no muestra un patron unico; interpretar junto al historial y al contexto del test."
            )
    if not train_parts:
        train_parts.append(
            "Sostener la capacidad dominante y priorizar la variable mas rezagada en el proximo bloque."
        )

    lines = [
        f"Alto: {', '.join(high_values) if high_values else 'sin variables > 0.5.'}",
        f"Bajo: {', '.join(low_values) if low_values else 'sin variables < -0.5.'}",
        f"Fisiologico: {' '.join(phys_parts)}",
        f"Biomecanico: {' '.join(bio_parts)}",
        f"Proximo bloque: {' '.join(dict.fromkeys(train_parts))}",
    ]
    if "E" in patterns:
        lines.append(PATTERN_LIBRARY["E"]["note"])
    return lines[:6]


def semaphore_label(z_value: float | int | None) -> str:
    if z_value is None or pd.isna(z_value):
        return "-"
    value = float(z_value)
    if value > 1.0:
        return "Verde"
    if 0.0 <= value <= 1.0:
        return "Amarillo"
    if -1.0 <= value < 0.0:
        return "Naranja"
    return "Rojo"


def _default_temporal_variables(athlete_df: pd.DataFrame, variables: list[str] | None = None) -> list[str]:
    if variables is not None:
        return [variable for variable in variables if variable in athlete_df.columns]

    ordered = [
        variable
        for variable, meta in VARIABLE_META.items()
        if meta.get("enabled_default", False)
    ]
    optional = ["DSI", "CMJ_rel_impulse"]
    selected = [variable for variable in ordered if variable in athlete_df.columns]
    for variable in optional:
        if variable in athlete_df.columns and athlete_df[variable].notna().any():
            selected.append(variable)
    return selected


def _restrict_history_to_current_source(
    working_df: pd.DataFrame,
    current_ts: pd.Timestamp,
    source: str | None = None,
) -> pd.DataFrame:
    """Deja en la serie temporal solo las mediciones de una misma fuente.

    Comparar la toma actual contra una anterior hecha con otro dispositivo
    convierte el sesgo de metodo en una senal de cambio. Por defecto se toma
    la fuente de la medicion actual; `source` permite fijarla explicitamente.
    """
    if working_df.empty or "Source" not in working_df.columns:
        return working_df

    normalized = working_df["Source"].map(normalize_source)
    if source is not None:
        return working_df[normalized == normalize_source(source)]

    at_current = working_df[normalized.reindex(working_df.index).notna() & (working_df["Date"] == current_ts)]
    reference_row = at_current.iloc[-1] if not at_current.empty else working_df.iloc[-1]
    current_source = normalize_source(reference_row.get("Source"))
    return working_df[normalized == current_source]


def compute_swc_delta(
    athlete_df: pd.DataFrame,
    current_date,
    variables: list[str] | None = None,
    source: str | None = None,
) -> pd.DataFrame:
    columns = [
        "Variable",
        "Label",
        "Valor_actual",
        "Valor_anterior",
        "Fecha_actual",
        "Fecha_anterior",
        "Delta_abs",
        "Delta_pct",
        "Threshold_abs",
        "Threshold_method",
        "Threshold_label",
        "N_valid",
        "Signal",
        "Higher_is_better",
        "Cross_era",
        "Comparison_note",
    ]
    if athlete_df is None or athlete_df.empty or "Date" not in athlete_df.columns:
        return pd.DataFrame(columns=columns)

    working_df = athlete_df.copy()
    working_df["Date"] = pd.to_datetime(working_df["Date"], errors="coerce").dt.normalize()
    current_ts = pd.Timestamp(current_date).normalize()
    working_df = working_df[working_df["Date"].notna() & (working_df["Date"] <= current_ts)].sort_values("Date")
    if working_df.empty:
        return pd.DataFrame(columns=columns)

    working_df = _restrict_history_to_current_source(working_df, current_ts, source)
    if working_df.empty:
        return pd.DataFrame(columns=columns)

    current_rows = working_df[working_df["Date"] == current_ts].sort_values("Date")
    current_row = current_rows.iloc[-1] if not current_rows.empty else working_df.iloc[-1]
    current_row_date = pd.Timestamp(current_row["Date"]).normalize()
    working_eras = era_series(working_df)

    selected_variables = _default_temporal_variables(working_df, variables=variables)
    rows: list[dict[str, object]] = []
    for variable in selected_variables:
        if variable not in VARIABLE_META or variable not in working_df.columns:
            continue

        meta = VARIABLE_META[variable]
        series = pd.to_numeric(working_df[variable], errors="coerce")
        valid_rows = working_df.loc[series.notna(), ["Date"]].copy()
        valid_rows[variable] = series.loc[series.notna()].values
        if valid_rows.empty:
            continue

        current_value = pd.to_numeric(pd.Series([current_row.get(variable)]), errors="coerce").iloc[0]
        previous_rows = valid_rows[valid_rows["Date"] < current_row_date].sort_values("Date")
        previous_value = pd.to_numeric(previous_rows[variable], errors="coerce").iloc[-1] if not previous_rows.empty else np.nan
        previous_date = previous_rows["Date"].iloc[-1] if not previous_rows.empty else pd.NaT
        valid_until_current = valid_rows[valid_rows["Date"] <= current_row_date]
        n_valid = int(len(valid_until_current))
        # PR L: IMTP y lo que sale de la velocidad integrada SI se comparan
        # entre eras (software/protocolo), con aviso. El umbral sale de la
        # serie de la era actual: el salto de protocolo no es error tipico.
        cross_era = False
        comparison_note = ""
        threshold_rows = valid_until_current
        if is_era_dependent(variable):
            eras = working_eras.reindex(valid_rows.index)
            current_era = working_eras.get(current_row.name, era_from_date(current_row_date))
            threshold_rows = valid_until_current[eras.reindex(valid_until_current.index) == current_era]
            if not previous_rows.empty and pd.notna(current_value):
                previous_era = eras.get(previous_rows.index[-1])
                comparison_note = cross_era_note(previous_era, current_era, variable)
                cross_era = bool(comparison_note)

        delta_abs = np.nan
        delta_pct = np.nan
        threshold_abs = np.nan
        threshold_method = pd.NA
        threshold_label = pd.NA
        signal = "sin dato anterior"

        # Una toma de este test con la altura por impulso inconsistente entre
        # la anterior valida y la actual: comparar contra una mas vieja diria
        # "vs evaluacion anterior" sin serlo. Ver compare_flight_time_height.
        flagged_tests = jump_height_tests_for_variable(variable)
        impulse_blocked = False
        if flagged_tests:
            window = working_df[working_df["Date"] <= current_row_date]
            if pd.notna(previous_date):
                window = window[window["Date"] > pd.Timestamp(previous_date).normalize()]
            impulse_blocked = any(
                set(flagged_tests) & set(jump_height_flagged_tests(window_row))
                for _, window_row in window.iterrows()
            )
        if impulse_blocked:
            previous_value = np.nan
            previous_date = pd.NaT
            signal = NO_IMPULSE_COMPARISON_SIGNAL
            cross_era = False
            comparison_note = ""

        if pd.notna(current_value) and pd.notna(previous_value):
            delta_abs = float(current_value) - float(previous_value)
            if float(previous_value) > 0:
                delta_pct = ((float(current_value) - float(previous_value)) / float(previous_value)) * 100

            threshold = resolve_change_threshold(
                variable,
                previous_value,
                pd.to_numeric(threshold_rows.sort_values("Date")[variable], errors="coerce").tolist(),
                swc_pct=float(meta["fallback_pct"]),
            )
            if pd.notna(threshold["threshold_abs"]):
                threshold_abs = float(threshold["threshold_abs"])
                threshold_method = threshold["method"]
                threshold_label = threshold["label"]

            if pd.notna(threshold_abs):
                threshold_abs = float(threshold_abs)
                direction = _variable_direction(meta)
                if direction == "context_dependent":
                    signal = (
                        "cambio relevante sin direccion"
                        if abs(delta_abs) > threshold_abs
                        else "sin cambio relevante sin direccion"
                    )
                elif direction == "higher_is_better":
                    if delta_abs > threshold_abs:
                        signal = "mejora relevante"
                    elif delta_abs < -threshold_abs:
                        signal = "caida relevante"
                    else:
                        signal = "sin cambio relevante"
                else:
                    if delta_abs < -threshold_abs:
                        signal = "mejora relevante"
                    elif delta_abs > threshold_abs:
                        signal = "caida relevante"
                    else:
                        signal = "sin cambio relevante"

        rows.append(
            {
                "Variable": variable,
                "Label": str(meta["label"]),
                "Valor_actual": float(current_value) if pd.notna(current_value) else np.nan,
                "Valor_anterior": float(previous_value) if pd.notna(previous_value) else np.nan,
                "Fecha_actual": current_row_date,
                "Fecha_anterior": pd.Timestamp(previous_date).normalize() if pd.notna(previous_date) else pd.NaT,
                "Delta_abs": float(delta_abs) if pd.notna(delta_abs) else np.nan,
                "Delta_pct": float(delta_pct) if pd.notna(delta_pct) else np.nan,
                "Threshold_abs": float(threshold_abs) if pd.notna(threshold_abs) else np.nan,
                "Threshold_method": threshold_method,
                "Threshold_label": threshold_label,
                "N_valid": n_valid,
                "Signal": signal,
                "Higher_is_better": bool(meta["higher_is_better"]),
                "Cross_era": cross_era,
                "Comparison_note": comparison_note,
            }
        )

    return pd.DataFrame(rows, columns=columns)


def build_jump_temporal_context(delta_df: pd.DataFrame) -> list[str]:
    if delta_df is None or delta_df.empty or "Signal" not in delta_df.columns:
        return []

    comparable = delta_df[delta_df["Signal"] != "sin dato anterior"].copy()
    if comparable.empty:
        return []

    lines: list[str] = []
    improvements = comparable[comparable["Signal"] == "mejora relevante"]
    declines = comparable[comparable["Signal"] == "caida relevante"]

    if not improvements.empty:
        improvement_date = pd.to_datetime(improvements["Fecha_anterior"], errors="coerce").dropna().max()
        improvement_vars = ", ".join(improvements["Label"].dropna().astype(str).unique().tolist())
        if pd.notna(improvement_date):
            lines.append(
                f"Respecto a la evaluacion anterior ({pd.Timestamp(improvement_date).strftime('%d/%m/%Y')}): mejora relevante en {improvement_vars}."
            )
        else:
            lines.append(f"Respecto a la evaluacion anterior: mejora relevante en {improvement_vars}.")

    if not declines.empty:
        decline_date = pd.to_datetime(declines["Fecha_anterior"], errors="coerce").dropna().max()
        decline_vars = ", ".join(declines["Label"].dropna().astype(str).unique().tolist())
        if pd.notna(decline_date):
            lines.append(
                f"Respecto a la evaluacion anterior ({pd.Timestamp(decline_date).strftime('%d/%m/%Y')}): caida relevante en {decline_vars}. Revisar contexto de carga previa."
            )
        else:
            lines.append(f"Respecto a la evaluacion anterior: caida relevante en {decline_vars}. Revisar contexto de carga previa.")

    if declines.empty and improvements.empty and comparable["Signal"].eq("sin cambio relevante").all():
        lines.append("Cambios sin relevancia practica respecto a la evaluacion anterior. Continuar seguimiento.")

    return lines


def compare_flight_time_height(
    history: pd.DataFrame,
    test: str,
    *,
    current_date: object = None,
    previous_date: object = None,
    source: str | None = None,
) -> dict[str, object] | None:
    """Cambio de altura por tiempo de vuelo entre dos tomas (vuelo vs vuelo).

    Mismo metodo en las dos puntas (h = g*t^2/8) y misma fuente. Umbral
    max(TE, SWC) con la serie por vuelo hasta la toma actual. Por defecto
    compara la ultima toma con vuelo contra la anterior con vuelo; con
    `previous_date` se puede pedir una punta fija (p. ej. la primera, para
    "Lo que lograste"). Devuelve None si falta alguna punta. Nunca se mezcla
    con la serie por impulso ni entra a radar, z o cohorte.
    """
    test = str(test).upper()
    column = FLIGHT_TIME_HEIGHT_COLUMNS.get(test)
    if column is None or history is None or history.empty or "Date" not in history.columns:
        return None
    working = history.copy()
    if column not in working.columns:
        working = add_flight_time_heights(working)
    if column not in working.columns:
        return None
    working["Date"] = pd.to_datetime(working["Date"], errors="coerce").dt.normalize()
    working[column] = pd.to_numeric(working[column], errors="coerce")
    working = working[working["Date"].notna() & working[column].notna()].sort_values("Date")
    if working.empty:
        return None

    if current_date is not None:
        current_ts = pd.Timestamp(current_date).normalize()
        working = working[working["Date"] <= current_ts]
        if working.empty or not (working["Date"] == current_ts).any():
            return None
    else:
        current_ts = working["Date"].iloc[-1]
    working = _restrict_history_to_current_source(working, current_ts, source)
    current_row = working[working["Date"] == current_ts].iloc[-1]
    earlier = working[working["Date"] < current_ts]
    if previous_date is not None:
        earlier = earlier[earlier["Date"] == pd.Timestamp(previous_date).normalize()]
    if earlier.empty:
        return None
    previous_row = earlier.iloc[-1]

    current_value = float(current_row[column])
    previous_value = float(previous_row[column])
    meta = FLIGHT_TIME_VARIABLE_META[column]
    threshold = resolve_change_threshold(
        column,
        previous_value,
        working[column].tolist(),
        swc_pct=float(meta["fallback_pct"]),
    )
    delta_abs = current_value - previous_value
    threshold_abs = threshold["threshold_abs"]
    if threshold_abs is None or pd.isna(threshold_abs):
        signal = "sin dato anterior"
    elif delta_abs > threshold_abs:
        signal = "mejora relevante"
    elif delta_abs < -threshold_abs:
        signal = "caida relevante"
    else:
        signal = "sin cambio relevante"
    return {
        "Variable": column,
        "Label": str(meta["label"]),
        "Method": FLIGHT_TIME_LABEL,
        "Test": test,
        "Valor_actual": current_value,
        "Valor_anterior": previous_value,
        "Fecha_actual": current_ts,
        "Fecha_anterior": pd.Timestamp(previous_row["Date"]).normalize(),
        "Delta_abs": delta_abs,
        "Delta_pct": (delta_abs / previous_value * 100) if previous_value > 0 else np.nan,
        "Threshold_abs": float(threshold_abs) if threshold_abs is not None and pd.notna(threshold_abs) else np.nan,
        "Threshold_method": threshold["method"],
        "Threshold_label": threshold["label"],
        "N_valid": int(len(working)),
        "Signal": signal,
        "Higher_is_better": True,
    }


# Un cambio de altura de salto de mas de +20% entre dos tomas no es
# imposible pero es raro entre bloques de entrenamiento: antes de celebrarlo
# se revisa tecnica y protocolo. No se muestra al atleta; el profe lo ve con
# la nota.
JUMP_HEIGHT_PLAUSIBILITY_PCT = 20.0
JUMP_HEIGHT_PLAUSIBILITY_VARIABLES = frozenset(
    {"CMJ_cm", "SJ_cm", "DJ_cm", *FLIGHT_TIME_HEIGHT_COLUMNS.values()}
)
UNUSUAL_CHANGE_NOTE = "cambio inusualmente grande: verificar técnica/protocolo"

# IMTP: +25% entre dos tomas suele ser aprendizaje de la tarea (primer IMTP,
# posicion, pretension) mas que fuerza nueva: la confiabilidad del pico
# isometrico se estabiliza despues de la familiarizacion (consenso IMTP:
# Comfort et al. 2019, Strength Cond J 41(2):57-79).
IMTP_PLAUSIBILITY_PCT = 25.0
IMTP_PLAUSIBILITY_VARIABLES = frozenset({"IMTP_N", "IMTP_relPF", "IMTP_relPF_net"})
UNUSUAL_IMTP_CHANGE_NOTE = "cambio inusualmente grande: verificar familiarización/protocolo"


def unusual_change_note(variable: object) -> str | None:
    if str(variable) in JUMP_HEIGHT_PLAUSIBILITY_VARIABLES:
        return UNUSUAL_CHANGE_NOTE
    if str(variable) in IMTP_PLAUSIBILITY_VARIABLES:
        return UNUSUAL_IMTP_CHANGE_NOTE
    return None


def is_unusual_jump_change(variable: object, delta_pct: object) -> bool:
    """Cambio implausible entre dos tomas: salto > +20%, IMTP > +25%."""
    pct = pd.to_numeric(pd.Series([delta_pct]), errors="coerce").iloc[0]
    if pd.isna(pct):
        return False
    if str(variable) in JUMP_HEIGHT_PLAUSIBILITY_VARIABLES:
        return float(pct) > JUMP_HEIGHT_PLAUSIBILITY_PCT
    if str(variable) in IMTP_PLAUSIBILITY_VARIABLES:
        return float(pct) > IMTP_PLAUSIBILITY_PCT
    return False


def compute_evaluation_changes(
    history: pd.DataFrame,
    current_date: object = None,
    variables: list[str] | None = None,
) -> pd.DataFrame:
    """Cambios de la ultima evaluacion contra la anterior, sobre TODO el historial.

    Motor unico de la tabla de cambios del PDF profe y de "Lo que lograste"
    (atleta, cliente, dashboard): `compute_swc_delta` (umbral max(TE, SWC),
    sin comparar a traves de una altura inconsistente) mas, cuando la
    comparacion por impulso de CMJ/SJ no es posible, la fila "por tiempo de
    vuelo" (vuelo contra vuelo). Agrega `Unusual`: cambio de altura de salto
    mayor a +20% entre dos tomas.
    """
    if history is None or history.empty or "Date" not in history.columns:
        return pd.DataFrame()
    if current_date is None:
        current_date = pd.to_datetime(history["Date"], errors="coerce").dropna().max()
    if current_date is None or pd.isna(current_date):
        return pd.DataFrame()
    delta_df = compute_swc_delta(history, current_date, variables=variables)
    if delta_df is None or delta_df.empty:
        return pd.DataFrame()

    extra_rows: list[dict[str, object]] = []
    for test in FLIGHT_TIME_HEIGHT_COLUMNS:
        impulse_rows = delta_df[delta_df["Variable"] == f"{test}_cm"]
        if impulse_rows.empty:
            continue
        impulse_row = impulse_rows.iloc[0]
        # La fila por vuelo (mismo metodo en las dos puntas) acompana a la
        # altura por impulso cuando esa no compara o cruza de era.
        if str(impulse_row.get("Signal")) not in {NO_IMPULSE_COMPARISON_SIGNAL, ERA_CHANGE_SIGNAL} and not bool(
            impulse_row.get("Cross_era")
        ):
            continue
        flight_row = compare_flight_time_height(history, test, current_date=current_date)
        if flight_row is not None:
            extra_rows.append({**flight_row, "Cross_era": False, "Comparison_note": ""})
    if extra_rows:
        extra = pd.DataFrame(extra_rows)
        ordered: list[pd.DataFrame] = []
        for _, row in delta_df.iterrows():
            ordered.append(row.to_frame().T)
            match = extra[extra["Test"] + "_cm" == row["Variable"]]
            if not match.empty:
                ordered.append(match.drop(columns=["Test", "Method"]))
        delta_df = pd.concat(ordered, ignore_index=True)
    delta_df = delta_df.reset_index(drop=True)
    delta_df["Cross_era"] = delta_df["Cross_era"].fillna(False).astype(bool)
    delta_df["Comparison_note"] = delta_df["Comparison_note"].fillna("").astype(str)
    delta_df["Unusual"] = [
        is_unusual_jump_change(variable, pct)
        for variable, pct in zip(delta_df["Variable"], delta_df["Delta_pct"])
    ]
    return delta_df


def _is_cross_era(row: pd.Series | dict[str, object]) -> bool:
    value = row.get("Cross_era") if hasattr(row, "get") else None
    return (value is True or str(value) == "True") and bool(str(row.get("Comparison_note") or "").strip())


def cross_era_rows(delta_df: pd.DataFrame | None) -> pd.DataFrame:
    """Filas que comparan tomas de distinta era (para el cartel de aviso)."""
    if delta_df is None or delta_df.empty or "Cross_era" not in delta_df.columns:
        return pd.DataFrame()
    return delta_df[[_is_cross_era(row) for _, row in delta_df.iterrows()]]


def build_jump_delta_display_table(delta_df: pd.DataFrame) -> pd.DataFrame:
    if delta_df is None or delta_df.empty:
        return pd.DataFrame(columns=["Variable", "Actual", "Anterior", "Delta abs", "Delta %", "Threshold", "Senal"])

    rows: list[dict[str, object]] = []
    for _, row in delta_df.iterrows():
        meta = VARIABLE_META.get(str(row["Variable"])) or FLIGHT_TIME_VARIABLE_META.get(str(row["Variable"]), {})
        formatter = meta.get("fmt", "{:.2f}")

        def _fmt_value(value) -> str:
            if value is None or pd.isna(value):
                return "-"
            return str(formatter).format(float(value))

        threshold_text = "-"
        threshold_value = row.get("Threshold_abs")
        threshold_method = row.get("Threshold_method")
        if pd.notna(threshold_value):
            threshold_text = _fmt_value(threshold_value)
            threshold_label = row.get("Threshold_label")
            if isinstance(threshold_label, str) and threshold_label.strip():
                threshold_text = f"{threshold_text} ({threshold_label})"
            elif isinstance(threshold_method, str) and threshold_method.strip():
                threshold_text = f"{threshold_text} ({threshold_method})"

        delta_pct = row.get("Delta_pct")
        delta_pct_text = f"{float(delta_pct):+.1f}%" if pd.notna(delta_pct) else "-"
        delta_abs = row.get("Delta_abs")
        delta_abs_text = _fmt_value(delta_abs) if pd.notna(delta_abs) else "-"
        if pd.notna(delta_abs):
            delta_abs_text = f"{float(delta_abs):+.{3 if row['Variable'] == 'EUR' else 2}f}".rstrip("0").rstrip(".")

        signal_text = TEMPORAL_SIGNAL_BADGES.get(str(row.get("Signal")), str(row.get("Signal", "-")))
        if row.get("Unusual") is True or str(row.get("Unusual")) == "True":
            signal_text = f"{signal_text} — {unusual_change_note(row['Variable']) or UNUSUAL_CHANGE_NOTE}"
        if _is_cross_era(row):
            signal_text = f"{signal_text} — ⚠ {row.get('Comparison_note')}"
        rows.append(
            {
                "Variable": row["Label"],
                "Actual": _fmt_value(row.get("Valor_actual")),
                "Anterior": _fmt_value(row.get("Valor_anterior")),
                "Delta abs": delta_abs_text,
                "Delta %": delta_pct_text,
                "Threshold": threshold_text,
                "Senal": signal_text,
            }
        )

    return pd.DataFrame(rows, columns=["Variable", "Actual", "Anterior", "Delta abs", "Delta %", "Threshold", "Senal"])


def compute_baseline_delta(
    athlete_df: pd.DataFrame,
    current_date,
    variables: list[str] | None = None,
    source: str | None = None,
) -> pd.DataFrame:
    """Cambio de la toma actual contra el baseline del atleta.

    Baseline = promedio de las primeras 3 tomas validas ANTERIORES a la
    actual (nunca la incluye). Una altura por impulso marcada como
    inconsistente no entra. La senal usa el mismo umbral max(TE, SWC) que la
    tabla de cambios, con la serie de la era actual. PR L: el baseline puede
    venir de otra era de medicion (software/protocolo); entonces se compara
    igual y la fila trae `Cross_era` y el aviso en `Comparison_note`.
    Con menos de 3 tomas previas: "baseline insuficiente".
    """
    columns = [
        "Variable",
        "Label",
        "Valor_actual",
        "Baseline_value",
        "Fecha_actual",
        "Baseline_start_date",
        "Baseline_end_date",
        "Delta_abs",
        "Delta_pct",
        "Threshold_abs",
        "Threshold_label",
        "Baseline_method",
        "N_valid",
        "Signal",
        "Higher_is_better",
        "Cross_era",
        "Comparison_note",
    ]
    if athlete_df is None or athlete_df.empty or "Date" not in athlete_df.columns:
        return pd.DataFrame(columns=columns)

    working_df = athlete_df.copy()
    working_df["Date"] = pd.to_datetime(working_df["Date"], errors="coerce").dt.normalize()
    current_ts = pd.Timestamp(current_date).normalize()
    working_df = working_df[working_df["Date"].notna() & (working_df["Date"] <= current_ts)].sort_values("Date")
    if working_df.empty:
        return pd.DataFrame(columns=columns)

    # Si las 3 primeras fueran de plataforma y la actual de alfombra, todo
    # delta posterior seria sesgo de dispositivo etiquetado como cambio.
    working_df = _restrict_history_to_current_source(working_df, current_ts, source)
    if working_df.empty:
        return pd.DataFrame(columns=columns)
    if any(column not in working_df.columns for column in FLIGHT_TIME_HEIGHT_COLUMNS.values()):
        working_df = add_flight_time_heights(working_df)

    current_rows = working_df[working_df["Date"] == current_ts].sort_values("Date")
    current_row = current_rows.iloc[-1] if not current_rows.empty else working_df.iloc[-1]
    current_row_date = pd.Timestamp(current_row["Date"]).normalize()
    working_eras = era_series(working_df)
    current_era = working_eras.get(current_row.name, era_from_date(current_row_date))

    selected_variables = list(_default_temporal_variables(working_df, variables=variables))
    if variables is None:
        # Fila por tiempo de vuelo despues de su altura por impulso.
        expanded: list[str] = []
        for variable in selected_variables:
            expanded.append(variable)
            for test, flight_column in FLIGHT_TIME_HEIGHT_COLUMNS.items():
                if variable == f"{test}_cm" and flight_column in working_df.columns:
                    expanded.append(flight_column)
        selected_variables = expanded

    rows: list[dict[str, object]] = []
    for variable in selected_variables:
        meta = VARIABLE_META.get(variable) or FLIGHT_TIME_VARIABLE_META.get(variable)
        if meta is None or variable not in working_df.columns:
            continue

        series = pd.to_numeric(working_df[variable], errors="coerce")
        valid = working_df[series.notna()].copy()
        valid[variable] = series[series.notna()]
        flagged_tests = set(jump_height_tests_for_variable(variable))
        if flagged_tests:
            keep = [not (flagged_tests & set(jump_height_flagged_tests(row))) for _, row in valid.iterrows()]
            valid = valid[keep]
        if valid.empty:
            continue
        prior = valid[valid["Date"] < current_row_date].sort_values("Date")
        era_dependent = is_era_dependent(variable)
        # PR L: el baseline cruza eras con aviso; el umbral usa la serie de la era actual.
        threshold_source = valid[valid["Date"] <= current_row_date]
        if era_dependent:
            threshold_source = threshold_source[working_eras.reindex(threshold_source.index) == current_era]

        current_value = pd.to_numeric(pd.Series([current_row.get(variable)]), errors="coerce").iloc[0]
        if pd.isna(current_value) and prior.empty:
            continue
        n_valid = int(len(prior))
        cross_era = False
        comparison_note = ""
        baseline_value = np.nan
        baseline_start_date = pd.NaT
        baseline_end_date = pd.NaT
        delta_abs = np.nan
        delta_pct = np.nan
        threshold_abs = np.nan
        threshold_label = pd.NA
        baseline_method = pd.NA
        if n_valid < BASELINE_MIN_VALID:
            signal = "baseline insuficiente"
        else:
            baseline_rows = prior.head(BASELINE_MIN_VALID)
            if era_dependent:
                baseline_eras = working_eras.reindex(baseline_rows.index)
                other = baseline_eras[baseline_eras != current_era]
                if not other.empty:
                    comparison_note = cross_era_note(other.iloc[0], current_era, variable)
                    cross_era = bool(comparison_note)
            baseline_value = float(pd.to_numeric(baseline_rows[variable], errors="coerce").mean())
            baseline_start_date = baseline_rows["Date"].iloc[0]
            baseline_end_date = baseline_rows["Date"].iloc[-1]
            baseline_method = BASELINE_METHOD
            signal = "sin dato actual"
            if pd.notna(current_value):
                delta_abs = float(current_value) - baseline_value
                if baseline_value > 0:
                    delta_pct = (delta_abs / baseline_value) * 100
                # Mismo umbral que "Cambios vs evaluacion anterior": la serie
                # de la misma era hasta la toma actual.
                series_values = pd.to_numeric(threshold_source[variable], errors="coerce").tolist()
                threshold = resolve_change_threshold(
                    variable, baseline_value, series_values, swc_pct=float(meta["fallback_pct"])
                )
                if pd.notna(threshold["threshold_abs"]):
                    threshold_abs = float(threshold["threshold_abs"])
                    threshold_label = threshold["label"]
                signal = _baseline_signal(_variable_direction(meta), delta_abs, threshold_abs)

        rows.append(
            {
                "Variable": variable,
                "Label": str(meta["label"]),
                "Valor_actual": float(current_value) if pd.notna(current_value) else np.nan,
                "Baseline_value": baseline_value,
                "Fecha_actual": current_row_date,
                "Baseline_start_date": pd.Timestamp(baseline_start_date).normalize() if pd.notna(baseline_start_date) else pd.NaT,
                "Baseline_end_date": pd.Timestamp(baseline_end_date).normalize() if pd.notna(baseline_end_date) else pd.NaT,
                "Delta_abs": float(delta_abs) if pd.notna(delta_abs) else np.nan,
                "Delta_pct": float(delta_pct) if pd.notna(delta_pct) else np.nan,
                "Threshold_abs": threshold_abs,
                "Threshold_label": threshold_label,
                "Baseline_method": baseline_method,
                "N_valid": n_valid,
                "Signal": signal,
                "Higher_is_better": bool(meta["higher_is_better"]),
                "Cross_era": cross_era,
                "Comparison_note": comparison_note,
            }
        )

    return pd.DataFrame(rows, columns=columns)


def _baseline_signal(direction: str, delta_abs: float, threshold_abs: float) -> str:
    """Senal vs baseline con umbral max(TE, SWC); sin umbral no se califica."""
    if pd.isna(threshold_abs):
        return "sin cambio vs baseline"
    if direction == "context_dependent":
        return "cambio vs baseline sin direccion" if abs(delta_abs) > threshold_abs else "sin cambio vs baseline"
    improves = delta_abs > threshold_abs if direction == "higher_is_better" else delta_abs < -threshold_abs
    worsens = delta_abs < -threshold_abs if direction == "higher_is_better" else delta_abs > threshold_abs
    if improves:
        return "mejora vs baseline"
    if worsens:
        return "caida vs baseline"
    return "sin cambio vs baseline"


def build_jump_baseline_display_table(baseline_df: pd.DataFrame) -> pd.DataFrame:
    if baseline_df is None or baseline_df.empty:
        return pd.DataFrame(columns=BASELINE_DISPLAY_COLUMNS)

    rows: list[dict[str, object]] = []
    for _, row in baseline_df.iterrows():
        meta = VARIABLE_META.get(str(row["Variable"])) or FLIGHT_TIME_VARIABLE_META.get(str(row["Variable"]), {})
        formatter = meta.get("fmt", "{:.2f}")

        def _fmt_value(value) -> str:
            if value is None or pd.isna(value):
                return "-"
            return str(formatter).format(float(value))

        delta_pct = row.get("Delta_pct")
        delta_pct_text = f"{float(delta_pct):+.1f}%" if pd.notna(delta_pct) else "-"
        delta_abs = row.get("Delta_abs")
        delta_abs_text = "-"
        if pd.notna(delta_abs):
            delta_abs_text = f"{float(delta_abs):+.{3 if row['Variable'] == 'EUR' else 2}f}".rstrip("0").rstrip(".")

        baseline_method = row.get("Baseline_method")
        if pd.notna(baseline_method):
            start_date = pd.to_datetime(row.get("Baseline_start_date"), errors="coerce")
            end_date = pd.to_datetime(row.get("Baseline_end_date"), errors="coerce")
            date_range = ""
            if pd.notna(start_date) and pd.notna(end_date):
                date_range = f" ({start_date.strftime('%d/%m/%Y')} - {end_date.strftime('%d/%m/%Y')})"
            method_text = f"Primeras 3 previas{date_range}"
        elif str(row.get("Signal")) == ERA_CHANGE_SIGNAL:
            method_text = f"Tomas previas de otra era (misma era: {int(row.get('N_valid', 0))}/{BASELINE_MIN_VALID})"
        else:
            method_text = f"Baseline insuficiente (N={int(row.get('N_valid', 0))}/{BASELINE_MIN_VALID})"
        threshold_value = row.get("Threshold_abs")
        threshold_text = _fmt_value(threshold_value) if pd.notna(threshold_value) else "-"
        if pd.notna(threshold_value) and isinstance(row.get("Threshold_label"), str) and row.get("Threshold_label"):
            threshold_text = f"{threshold_text} ({row.get('Threshold_label')})"

        rows.append(
            {
                "Variable": row["Label"],
                "Actual": _fmt_value(row.get("Valor_actual")),
                "Baseline": _fmt_value(row.get("Baseline_value")),
                "Delta abs": delta_abs_text,
                "Delta %": delta_pct_text,
                "Threshold": threshold_text,
                "Metodo": method_text,
                "Senal": BASELINE_SIGNAL_BADGES.get(str(row.get("Signal")), str(row.get("Signal", "-")))
                + (f" — ⚠ {row.get('Comparison_note')}" if _is_cross_era(row) else ""),
            }
        )

    return pd.DataFrame(rows, columns=BASELINE_DISPLAY_COLUMNS)


def _format_profile_source_date(value: object) -> str:
    parsed = pd.to_datetime(value, errors="coerce")
    return parsed.strftime("%d/%m/%Y") if pd.notna(parsed) else "-"


def _format_composite_metric_value(value: object, unit: str, digits: int) -> str:
    numeric = pd.to_numeric(pd.Series([value]), errors="coerce").iloc[0]
    if pd.isna(numeric):
        return "-"
    formatted = f"{float(numeric):.{digits}f}"
    return formatted if unit in {"", "ratio"} else f"{formatted} {unit}"


def _latest_valid_numeric_row(df: pd.DataFrame, column: str) -> pd.Series | None:
    if column not in df.columns:
        return None
    values = pd.to_numeric(df[column], errors="coerce")
    valid = df.loc[values.notna()].copy()
    if valid.empty:
        return None
    if "Date" in valid.columns:
        valid["Date"] = pd.to_datetime(valid["Date"], errors="coerce")
        valid = valid.sort_values("Date", ascending=False)
    return valid.iloc[0]


def _latest_valid_numeric_source_row(
    df: pd.DataFrame,
    columns: tuple[str, ...],
) -> tuple[pd.Series, str] | None:
    best: tuple[pd.Series, str] | None = None
    best_key: tuple[int, int] | None = None

    for priority, column in enumerate(columns):
        row = _latest_valid_numeric_row(df, column)
        if row is None:
            continue
        parsed_date = pd.to_datetime(row.get("Date"), errors="coerce")
        date_key = int(parsed_date.value) if pd.notna(parsed_date) else -1
        candidate_key = (date_key, -priority)
        if best_key is None or candidate_key > best_key:
            best = (row, column)
            best_key = candidate_key

    return best


def row_has_primary_profile_data(row: pd.Series | dict[str, object]) -> bool:
    row_series = row if isinstance(row, pd.Series) else pd.Series(row)
    for column in PRIMARY_PROFILE_SOURCE_COLUMNS:
        numeric = pd.to_numeric(pd.Series([row_series.get(column)]), errors="coerce").iloc[0]
        if pd.notna(numeric):
            return True
    return False


def select_primary_profile_row(
    jump_df: pd.DataFrame,
    selected_date: object | None = None,
) -> pd.Series | None:
    data = _prepare_jump_df(jump_df)
    if data.empty:
        return None

    selected_timestamp = pd.to_datetime(selected_date, errors="coerce")
    if pd.notna(selected_timestamp) and "Date" in data.columns:
        same_day_rows = data.loc[data["Date"] == selected_timestamp.normalize()].copy()
        if not same_day_rows.empty:
            same_day_rows = same_day_rows.sort_values("Date", ascending=False)
            for _, row in same_day_rows.iterrows():
                if row_has_primary_profile_data(row):
                    return row

    if "Date" in data.columns:
        data = data.sort_values("Date", ascending=False)
    for _, row in data.iterrows():
        if row_has_primary_profile_data(row):
            return row
    return None


def _prepared_or_prepare(jump_df: pd.DataFrame) -> pd.DataFrame:
    """El frame tal cual si ya paso por `_prepare_jump_df`; si no, se prepara.

    Re-preparar un historial ya preparado (y filtrado a un atleta) sin
    `profile_df` recalculaba los z: el z de literatura fresco pisaba el de
    cohorte. El PDF profe mostraba asi dos z distintos para la misma toma
    (tabla 1.25 vs cuadrante 1.29 en CMJ). Una sola fuente: la que preparo el
    llamador, con su cohorte.
    """
    if jump_df is None or jump_df.empty:
        return pd.DataFrame()
    if (
        JUMP_PREPARED_COLUMN in jump_df.columns
        and jump_df[JUMP_PREPARED_COLUMN].fillna(False).astype(bool).all()
    ):
        return jump_df.copy()
    return _prepare_jump_df(jump_df)


def build_composite_profile_snapshot(jump_df: pd.DataFrame) -> tuple[pd.Series | None, pd.DataFrame]:
    """Perfil compuesto: ultimo dato valido por variable (con su fecha de origen).

    Dentro de la app se calcula una vez por contenido del historial y se
    comparte entre Hoy (Perfiles de desarrollo), Atleta (Evaluacion, Resumen)
    y el payload del PDF: todos le pasan el mismo frame. Fuera de Streamlit
    es una llamada directa.
    """
    from modules.derived_cache import cached_call

    return cached_call("jump_analysis.build_composite_profile_snapshot", _compute_composite_profile_snapshot, jump_df)


def _compute_composite_profile_snapshot(jump_df: pd.DataFrame) -> tuple[pd.Series | None, pd.DataFrame]:
    data = _prepared_or_prepare(jump_df)
    if data.empty:
        return None, pd.DataFrame(columns=["Variable", "Fecha origen"])

    if "Date" in data.columns:
        data = data.sort_values("Date", ascending=False)

    athlete_name = None
    if "Athlete" in data.columns:
        athlete_candidates = data["Athlete"].dropna()
        athlete_name = athlete_candidates.iloc[0] if not athlete_candidates.empty else None

    snapshot: dict[str, object] = {
        "Athlete": athlete_name,
        "Profile_Composed": True,
    }
    source_rows: list[dict[str, object]] = []

    for label, value_col, _, z_col, _ in COMPOSITE_PROFILE_METRICS:
        source = (
            _latest_valid_numeric_source_row(data, ("IMTP_relPF", "IMTP_N"))
            if value_col == "IMTP_relPF"
            else _latest_valid_numeric_source_row(data, (value_col,))
        )
        if source is None:
            snapshot[f"{value_col}__source_date"] = "-"
            source_rows.append({"Variable": label, "Fecha origen": "-"})
            continue

        source_row, source_value_col = source
        source_date = _format_profile_source_date(source_row.get("Date"))
        source_date_iso = _format_profile_source_iso_date(source_row.get("Date"))
        source_z_col = "IMTP_N_Z" if source_value_col == "IMTP_N" else z_col
        snapshot[source_value_col] = source_row.get(source_value_col)
        resolved_source_z = (
            resolve_zscore(source_row, source_z_col)
            if source_z_col != "IMTP_N_Z"
            else _coalesced_numeric_value(source_row, "IMTP_N_Z")
        )
        snapshot[source_z_col] = resolved_source_z
        # La procedencia viaja con el z. Sin esto el perfil compuesto copiaba
        # el numero pero perdia de donde salio, y toda superficie que lo lee lo
        # descartaba por no poder verificar que no fuera un desvio prestado.
        snapshot[f"{source_z_col}_source"] = z_source_of(source_row, source_z_col)
        for suffix in ("_reference_source", "_percentile", "_rank", "_cohort_n"):
            snapshot[f"{source_z_col}{suffix}"] = source_row.get(f"{source_z_col}{suffix}")
        snapshot[f"{value_col}__source_date"] = source_date
        snapshot[f"{value_col}__source_date_iso"] = source_date_iso
        snapshot[f"{source_value_col}__source_date"] = source_date
        snapshot[f"{source_value_col}__source_date_iso"] = source_date_iso
        if value_col == "DJ_tc_ms":
            tc_z = resolve_zscore(source_row, "TC_inv_Z")
            tc_origin = z_source_of(source_row, "TC_inv_Z")
            snapshot["TC_inv_Z"] = tc_z
            snapshot["DJtc_Z"] = tc_z
            snapshot["TC_inv_Z_source"] = tc_origin
            snapshot["DJtc_Z_source"] = tc_origin
            for suffix in ("_reference_source", "_percentile", "_rank", "_cohort_n"):
                snapshot[f"TC_inv_Z{suffix}"] = source_row.get(f"TC_inv_Z{suffix}")
        if value_col == "IMTP_relPF":
            snapshot["IMTP_N"] = source_row.get("IMTP_N")
            snapshot["IMTP_relPF_net"] = source_row.get("IMTP_relPF_net")
            snapshot[IMTP_QUALITY_FLAG_COLUMN] = source_row.get(IMTP_QUALITY_FLAG_COLUMN)
            snapshot[IMTP_ERA_FIELD] = _row_era(source_row)
            if source_value_col == "IMTP_relPF":
                imtp_z = resolve_zscore(source_row, "IMTP_relPF_Z")
                snapshot["IMTP_relPF_Z"] = imtp_z
                snapshot["IMTP_Z"] = imtp_z
            else:
                snapshot["IMTP_N_Z"] = _coalesced_numeric_value(source_row, "IMTP_N_Z")

        source_rows.append(
            {
                "Variable": label,
                "Fecha origen": source_date,
            }
        )

    for field in COMPOSITE_PROFILE_SUPPORT_FIELDS:
        if field in snapshot:
            continue
        source_row = _latest_valid_numeric_row(data, field)
        if source_row is not None:
            snapshot[field] = source_row.get(field)
            snapshot[f"{field}__source_date"] = _format_profile_source_date(source_row.get("Date"))
            snapshot[f"{field}__source_date_iso"] = _format_profile_source_iso_date(source_row.get("Date"))

    # Ejes del radar que no estan en la tabla compuesta (DJ RSI): mismo z,
    # origen y referencia que su ultima toma valida.
    composite_value_cols = {metric[1] for metric in COMPOSITE_PROFILE_METRICS} | {"IMTP_N"}
    for _, axis_value_col, _, axis_z_col in (*RADAR_FULL_AXES, RADAR_CMJ_FLIGHT_AXIS):
        if axis_value_col in composite_value_cols or snapshot.get(f"{axis_z_col}_source"):
            continue
        source_row = _latest_valid_numeric_row(data, axis_value_col)
        if source_row is None:
            continue
        snapshot.setdefault(axis_value_col, source_row.get(axis_value_col))
        snapshot[axis_z_col] = resolve_zscore(source_row, axis_z_col)
        for suffix in ("_source", "_reference_source", "_percentile", "_rank", "_cohort_n"):
            snapshot[f"{axis_z_col}{suffix}"] = source_row.get(f"{axis_z_col}{suffix}")

    for primary_col, alias_col in ZSCORE_ALIAS_GROUPS:
        z_value = resolve_zscore(snapshot, primary_col)
        if z_value is None:
            continue
        snapshot[primary_col] = z_value
        snapshot[alias_col] = z_value

    snapshot_df = pd.DataFrame([snapshot])
    if "EUR" in snapshot_df.columns:
        snapshot_df = calc_nm_profile(snapshot_df)
    snapshot_row = snapshot_df.iloc[0]
    return snapshot_row, pd.DataFrame(source_rows, columns=["Variable", "Fecha origen"])


def _count_renderable_radar_axes(row: pd.Series | dict[str, object]) -> int:
    row_series = row if isinstance(row, pd.Series) else pd.Series(row)
    axes, _ = _available_radar_axes(row_series)
    renderable = 0
    for _, _, _, z_col in axes:
        z_value = resolve_zscore(row_series, z_col)
        if z_value is not None and pd.notna(z_value):
            renderable += 1
    return renderable


def build_profile_radar_row(jump_df: pd.DataFrame) -> pd.Series | None:
    """Choose the safest radar row, upgrading to a composed snapshot only when it adds axes."""
    data = _prepared_or_prepare(jump_df)
    if data.empty:
        return None

    if "Date" in data.columns:
        data = data.sort_values("Date")
    latest_row = data.iloc[-1]

    composite_row, _ = build_composite_profile_snapshot(data)
    if composite_row is None:
        return latest_row

    if _count_renderable_radar_axes(composite_row) > _count_renderable_radar_axes(latest_row):
        return composite_row
    return latest_row


def build_composite_profile_metric_rows(row: pd.Series | dict[str, object]) -> list[dict[str, object]]:
    row_series = row if isinstance(row, pd.Series) else pd.Series(row)
    rows: list[dict[str, object]] = []

    for label, value_col, unit, z_col, digits in COMPOSITE_PROFILE_METRICS:
        display_spec = _composite_metric_display_spec(row_series, value_col, unit, z_col, digits)
        label = str(display_spec.get("label") or label)
        display_value_col = str(display_spec["value_col"])
        display_unit = str(display_spec["unit"])
        display_z_col = str(display_spec["z_col"])
        display_digits = int(display_spec["digits"])

        value = pd.to_numeric(pd.Series([row_series.get(display_value_col)]), errors="coerce").iloc[0]
        z_value = resolve_zscore(row_series, display_z_col)
        rounded_value = round(float(value), display_digits) if pd.notna(value) else None
        z_score_display = round(float(z_value), 2) if pd.notna(z_value) else "\u2014"
        rows.append(
            {
                "Variable": label,
                "Valor": _format_composite_metric_value(rounded_value, display_unit, display_digits),
                "Unidad": display_unit,
                "Z-score": z_score_display,
                "Origen / referencia": (
                    row_series.get(f"{display_value_col}__source_date", None)
                    or row_series.get(f"{value_col}__source_date", "-")
                    or "-"
                ),
                "Etiqueta visible profesional": label,
                "Direccion": COMPOSITE_PROFILE_DIRECTIONS.get(display_value_col, "higher_is_better"),
                "value_col": display_value_col,
                "z_col": display_z_col,
            }
        )
    return rows


def build_composite_profile_metric_table(row: pd.Series | dict[str, object]) -> pd.DataFrame:
    rows = build_composite_profile_metric_rows(row)
    return pd.DataFrame(rows, columns=["Variable", "Valor", "Z-score", "Origen / referencia"])


def build_jump_metric_table(row: pd.Series | dict[str, object]) -> pd.DataFrame:
    row_series = row if isinstance(row, pd.Series) else pd.Series(row)
    axes, _ = _available_radar_axes(row_series)
    rows: list[dict[str, object]] = []

    for label, value_col, unit, z_col in axes:
        value = pd.to_numeric(pd.Series([row_series.get(value_col)]), errors="coerce").iloc[0]
        z_value = resolve_zscore(row_series, z_col)
        rows.append(
            {
                "Variable": label,
                "Valor": round(float(value), 3) if pd.notna(value) else None,
                "Unidad": unit,
                "Z": round(float(z_value), 2) if pd.notna(z_value) else "-",
                "Semaforo": semaphore_label(z_value),
            }
        )

    rel_impulse = pd.to_numeric(pd.Series([row_series.get("CMJ_rel_impulse")]), errors="coerce").iloc[0]
    if pd.notna(rel_impulse):
        rel_impulse_z = pd.to_numeric(
            pd.Series([row_series.get("CMJ_rel_impulse_Z")]),
            errors="coerce",
        ).iloc[0]
        rows.append(
            {
                "Variable": "Impulso Relativo Propulsivo",
                "Valor": round(float(rel_impulse), 3),
                "Unidad": "N·s/kg",
                "Z": round(float(rel_impulse_z), 2) if pd.notna(rel_impulse_z) else "-",
                "Semaforo": semaphore_label(rel_impulse_z),
            }
        )
    return pd.DataFrame(rows)


# Umbral de masa corporal a partir del cual la altura de salto sola subestima
# la capacidad propulsiva. En McMahon et al. 2022 los forwards de rugby league
# saltan 2,3 cm menos que los backs (34,1 vs 36,4 cm) pero tienen 22,3 N*s mas
# de momentum (262,6 vs 240,3): las dos metricas ordenan a la misma poblacion al
# revés, asi que el eje decide quien aparece a la derecha del cuadrante.
HEAVY_BW_THRESHOLD_KG = 85.0

# Unico deporte de `DEPORTE_OPTIONS` con evidencia publicada de momentum en la
# tabla de referencia. El resto entra por masa corporal si corresponde, en vez
# de por una lista de deportes que suene a colision.
COLLISION_DEPORTES: frozenset[str] = frozenset({"Rugby"})

# Cuando la proporcion de atletas por encima del umbral cae en esta banda, el
# plantel esta repartido y ningun eje unico lo describe bien. No se inventa un
# criterio: se declara que la eleccion no fue limpia, igual que con las cohortes
# de 5-7 atletas.
_HEAVY_SHARE_AMBIGUOUS_BAND = (0.35, 0.65)


class SecondaryQuadrantXSpec(NamedTuple):
    """Eje X del cuadrante secundario, con el motivo que lo eligio.

    Se devuelve el motivo junto al eje porque el eje solo no se puede auditar:
    un mismo atleta cae en cuadrantes distintos segun la metrica elegida, y sin
    el motivo no hay forma de saber si la regla acerto.
    """

    x_col: str
    x_label: str
    reason: str
    is_ambiguous: bool = False


def _team_deportes(
    df: pd.DataFrame, profile_df: pd.DataFrame | None
) -> pd.Series:
    """Deporte canonico por atleta.

    El deporte vive en el perfil desde que la cohorte se modela por clase y
    sexo; el frame de saltos se acepta como respaldo para los llamados que
    todavia no enhebran el perfil.
    """
    for frame in (profile_df, df):
        if not isinstance(frame, pd.DataFrame) or frame.empty:
            continue
        column = next(
            (col for col in ("Deporte", "deporte", "Sport", "sport") if col in frame.columns),
            None,
        )
        if column is None:
            continue
        values = frame[column].map(normalize_deporte).dropna()
        if not values.empty:
            return values
    return pd.Series(dtype=object)


def choose_secondary_quadrant_x_spec(
    df: pd.DataFrame, profile_df: pd.DataFrame | None = None
) -> SecondaryQuadrantXSpec:
    """Elige el eje X del cuadrante secundario y declara por que.

    Es el unico punto de decision: el dashboard y el reporte llaman aca, de modo
    que no pueden divergir. Antes el reporte tomaba la primera columna presente
    en el frame y la rotulaba siempre "CMJ z", asi que el mismo atleta podia
    caer en cuadrantes distintos en pantalla y en el PDF, con una etiqueta que
    podia mentir.

    Decide por mayoria de atletas, no por promedio: un solo pesado no tiene que
    correr el eje de todo el plantel, porque el eje Y es IMTP relPF (N/kg) y con
    momentum en X el liviano queda castigado por su masa en un eje y premiado en
    el otro.
    """
    cmj = SecondaryQuadrantXSpec("CMJ_Z", "CMJ z", "")
    momentum = SecondaryQuadrantXSpec("Jump_Momentum_Z", "Jump Momentum z", "")
    threshold_text = f"{int(HEAVY_BW_THRESHOLD_KG)} kg"

    deportes = _team_deportes(df, profile_df)
    if not deportes.empty:
        collision_share = float(deportes.isin(COLLISION_DEPORTES).mean())
        if collision_share > 0.5:
            return momentum._replace(
                reason=(
                    f"Eje X: Jump Momentum — la mayoria del plantel practica un deporte de "
                    f"colision ({collision_share:.0%}), donde la altura de salto sola subestima "
                    f"la capacidad propulsiva del atleta pesado (McMahon et al. 2022). "
                    f"Umbral de masa corporal: {threshold_text}."
                )
            )

    body_mass = pd.to_numeric(
        df.get("BW_kg", pd.Series(dtype=float)), errors="coerce"
    ).dropna()
    if body_mass.empty:
        return cmj._replace(
            reason=(
                f"Eje X: CMJ — el plantel esta sin peso corporal cargado, asi que no se "
                f"puede evaluar el umbral de {threshold_text} ni calcular momentum."
            )
        )

    heavy_share = float((body_mass > HEAVY_BW_THRESHOLD_KG).mean())
    low, high = _HEAVY_SHARE_AMBIGUOUS_BAND
    is_ambiguous = low <= heavy_share <= high
    chosen = momentum if heavy_share > 0.5 else cmj
    metric_name = "Jump Momentum" if chosen is momentum else "CMJ"
    reason = (
        f"Eje X: {metric_name} — {heavy_share:.0%} del plantel supera los {threshold_text}."
    )
    if is_ambiguous:
        reason += (
            " El plantel esta repartido a los dos lados del umbral, asi que ningun eje "
            "unico lo describe bien: leer las posiciones relativas con cautela."
        )
    return chosen._replace(reason=reason, is_ambiguous=is_ambiguous)


def _merge_duplicate_athlete_date_rows(jump_df: pd.DataFrame) -> pd.DataFrame:
    """Fusiona tests del mismo atleta, fecha y fuente en una fila.

    La fuente entra en la clave: un CMJ de plataforma y un CMJ de MyJump2 del
    mismo dia son dos mediciones distintas del mismo fenomeno, no dos partes
    de una misma bateria. Fusionarlos haria que una pise a la otra.
    """
    if jump_df.empty or not {"Athlete", "Date"}.issubset(jump_df.columns):
        return jump_df

    key_cols = ["Athlete", "Date"]
    if "Source" in jump_df.columns:
        key_cols.append("Source")

    if not jump_df.duplicated(subset=key_cols).any():
        return jump_df

    merged_rows: list[dict[str, object]] = []
    grouped = jump_df.sort_values(key_cols).groupby(key_cols, sort=False, dropna=False)
    for _, group in grouped:
        merged_row: dict[str, object] = {key: group.iloc[-1][key] for key in key_cols}
        if "Device" in group.columns:
            device_values = group["Device"].dropna()
            if not device_values.empty:
                merged_row["Device"] = device_values.iloc[-1]
        for flag_column in (
            IMTP_QUALITY_FLAG_COLUMN,
            PLATFORM_BW_FLAG_COLUMN,
            PLATFORM_BW_DETAIL_COLUMN,
            JUMP_HEIGHT_FLAG_COLUMN,
            JUMP_HEIGHT_DETAIL_COLUMN,
        ):
            if flag_column in group.columns:
                flag_values = group[flag_column].dropna()
                if not flag_values.empty:
                    merged_row[flag_column] = flag_values.iloc[-1]
        for column in group.columns:
            if column in key_cols or column in NON_NUMERIC_EVALUATION_COLUMNS:
                continue

            numeric_values = pd.to_numeric(group[column], errors="coerce")
            if column == "BW_kg":
                positive_values = numeric_values[(numeric_values.notna()) & (numeric_values > 0)]
                if not positive_values.empty:
                    merged_row[column] = positive_values.iloc[-1]
                    continue

            valid_values = numeric_values[numeric_values.notna()]
            if not valid_values.empty:
                merged_row[column] = valid_values.iloc[-1]

        merged_rows.append(merged_row)

    return pd.DataFrame(merged_rows)


def _prepare_jump_df(jump_df: pd.DataFrame, profile_df: pd.DataFrame | None = None) -> pd.DataFrame:
    """Normalize the unified evaluations table and recompute derived metrics.

    Dentro de la app (Streamlit) el resultado se memoiza por contenido de
    ``jump_df`` y ``profile_df``: el z del plantel no depende del atleta
    elegido, y un solo payload de Profile lo recalculaba tres veces (~2 s
    cada vez con 30 atletas). Fuera de Streamlit es una llamada directa.
    """
    from modules.derived_cache import cached_call

    return cached_call("jump_analysis._prepare_jump_df", _compute_prepared_jump_df, jump_df, profile_df)


def _compute_prepared_jump_df(jump_df: pd.DataFrame, profile_df: pd.DataFrame | None = None) -> pd.DataFrame:
    if jump_df is None or jump_df.empty:
        return pd.DataFrame()

    result = jump_df.copy()
    result = _normalize_legacy_imtp_rfd_aliases_frame(result)
    if "Athlete" in result.columns:
        result["Athlete"] = result["Athlete"].map(normalize_athlete_name)
    if "Date" in result.columns:
        result["Date"] = pd.to_datetime(result["Date"], errors="coerce").dt.normalize()
    # Source siempre presente y canonico antes de cualquier calculo: todo lo
    # que sigue lo usa como clave de particion.
    result["Source"] = (
        result["Source"].map(normalize_source)
        if "Source" in result.columns
        else DEFAULT_SOURCE
    )

    # Las columnas `*_Z_source` son texto: declaran de donde salio cada z. Si
    # entraran al casteo numerico se convertirian en NaN y el z que acompanan
    # quedaria sin procedencia, o sea descartado. Es la misma trampa que
    # `NON_NUMERIC_EVALUATION_COLUMNS` evita para Source y Device, pero por
    # sufijo, porque hay una columna de estas por metrica.
    numeric_cols = [
        col
        for col in result.columns
        if col not in NON_NUMERIC_EVALUATION_COLUMNS and not col.endswith("_source")
    ]
    for col in numeric_cols:
        result[col] = pd.to_numeric(result[col], errors="coerce")

    valid_subset = [col for col in ["Athlete", "Date"] if col in result.columns]
    result = result.dropna(subset=valid_subset)
    if result.empty:
        return pd.DataFrame()

    result = _merge_duplicate_athlete_date_rows(result)
    # Reglas de validez antes de cualquier derivada: peso invalido no genera
    # relativas y una IMTP con pretension alta no aporta RFD/Force@ms a nada.
    # La regla de peso de plataforma mira el peso crudo (distingue un 0
    # exportado de un vacio), asi que va antes de sanearlo. El peso de una
    # evaluacion cercana se resuelve despues, solo para relativas de la app.
    result = apply_platform_body_weight_quality(result)
    # Altura por impulso que no cierra con el tiempo de vuelo: fuera de todo
    # calculo antes de derivar EUR, momentum y z-scores.
    result = apply_jump_height_consistency(result)
    # Serie por tiempo de vuelo para toda toma con vuelo (solo vuelo-vs-vuelo).
    result = add_flight_time_heights(result)
    # RSI-mod real (impulso / contraccion, solo Involution); el "RSI" de Valkyria no lo es.
    result = add_cmj_mrsi(result)
    result = sanitize_body_weight(result)
    result = impute_body_weight(result)
    result = apply_imtp_quality(result)
    result = promote_legacy_dri_to_dj_rsi(result)
    result = calc_eur(result)
    result = calc_dj_rsi(result)
    result = calc_dri(result)
    result = calc_dsi(result)
    result = calc_imtp_rel_pf(result)
    result = calc_jump_momentum(result)
    result = calc_zscores(result, profile_df=profile_df)
    result = calc_nm_profile(result)

    for column, digits in (
        ("EUR", 3),
        ("DJ_RSI", 3),
        ("DRI", 3),
        ("DSI", 3),
        ("IMTP_relPF", 2),
        ("IMTP_relPF_net", 2),
        ("Jump_Momentum", 1),
    ):
        _round_column(result, column, digits)

    result[JUMP_PREPARED_COLUMN] = True
    return result.sort_values(["Athlete", "Date", "Source"]).reset_index(drop=True)


def _records_to_jump_df(records: list[dict]) -> pd.DataFrame:
    """Consolidate individual test records into one row per athlete/date/source."""
    if not records:
        return pd.DataFrame()

    rows: dict[tuple[str, pd.Timestamp, str], dict[str, object]] = {}
    for record in records:
        athlete = normalize_athlete_name(record.get("Athlete", ""))
        date = pd.to_datetime(record.get("Date"), errors="coerce")
        if not athlete or pd.isna(date):
            continue

        # La fuente forma parte de la clave de consolidacion: tests de
        # dispositivos distintos no se agrupan en una misma fila aunque
        # compartan atleta y fecha.
        source = normalize_source(record.get("Source"))
        key = (athlete, date.normalize(), source)
        row = rows.setdefault(
            key,
            {"Athlete": athlete, "Date": date.normalize(), "Source": source},
        )
        for field, value in record.items():
            if (
                field in {"Athlete", "Date", "Source", "test_type"}
                or field.endswith("_reps")
                or field.startswith("__")
            ):
                continue
            if field == "BW_kg":
                numeric_value = pd.to_numeric(pd.Series([value]), errors="coerce").iloc[0]
                existing_bw = pd.to_numeric(pd.Series([row.get(field)]), errors="coerce").iloc[0]
                if pd.notna(existing_bw) and existing_bw > 0 and (pd.isna(numeric_value) or numeric_value <= 0):
                    continue
            if value is not None and not (isinstance(value, float) and np.isnan(value)):
                row[field] = value

    return _prepare_jump_df(pd.DataFrame(rows.values()))
