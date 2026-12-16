"""PR W: el dashboard dice de la carga lo mismo que el PDF profe.

Se levanta app.py con AppTest sobre el store sintetico de los PDF (Ignacio,
Lucas y Mateo; reloj al domingo 22/11) y se compara cada vista contra el
payload del PDF (`report_generator.athlete_load_readout`, armado con el
mismo estado de sesion) y contra el texto del PDF profe:

- Hoy: KPI de registro (% RPE, % bienestar, "Para ver su carga") y Bloque 1
  (ACWR, lectura de carga; monotonia/strain en la semana analizada del PDF).
- Atleta > Resumen: tarjeta de ACWR, registro y carga.
- Atleta > Carga y bienestar: ACWR, monotonia, strain, registro y carga.
- Atleta > Recorrido: el payload que recibe el componente.
- Equipo > Carga del grupo: la fila del atleta.
- Mateo (sin entrenar desde el 06/11): una sola linea de carga, "Sin
  entrenamientos desde 06/11" en todas las superficies, sin "No evaluable"
  y sin pedido de registro.
"""

from __future__ import annotations

import html
import importlib
import os
import re
import shutil
import unicodedata
import unittest
import uuid
from contextlib import ExitStack
from html.parser import HTMLParser
from io import BytesIO
from pathlib import Path
from unittest import mock

import pandas as pd
from streamlit.testing.v1 import AppTest

from modules import report_generator as rg
from modules.app_clock import frozen_app_now
from tests.test_acwr_single_gate import CUT, NOW, _cut_frames
from tests.test_athlete_journey import COHORT, LOW, _profiles, _raw, _raw_takes, _rpe, _wellness

APP_PY = Path(__file__).resolve().parent.parent / "app.py"
TMP_ROOT = Path(__file__).resolve().parent / ".tmp_load_contract"
ATHLETES = (COHORT, LOW, CUT)
INACTIVE = "Sin entrenamientos desde 06/11"


def _plain(text: object) -> str:
    text = re.sub(r"<[^>]+>", " ", str(text))
    text = unicodedata.normalize("NFKD", text)
    text = "".join(char for char in text if not unicodedata.combining(char))
    return re.sub(r"\s+", " ", text).strip().lower()


def _frames(at: AppTest) -> list[pd.DataFrame]:
    out = []
    for element in at.dataframe:
        value = element.value
        out.append(value.data if hasattr(value, "data") else value)
    return out


def _table_with(at: AppTest, column: str) -> pd.DataFrame:
    for frame in _frames(at):
        if column in frame.columns:
            return frame.reset_index(drop=True)
    raise AssertionError(f"No hay tabla con la columna {column}")


def _row(table: pd.DataFrame, athlete: str) -> pd.Series:
    match = table[table["Atleta"].astype(str).str.startswith(athlete)]
    if match.empty:
        raise AssertionError(f"{athlete} no esta en la tabla {list(table.columns)}")
    return match.iloc[0]


def _texts(at: AppTest) -> str:
    parts = [str(e.value) for e in [*at.markdown, *at.caption, *at.info, *at.warning, *at.success]]
    return _plain(" ".join(parts))


class _HoyTableParser(HTMLParser):
    """Filas de la tabla HTML del Bloque 1 de Hoy (`data-table="hoy-carga-semanal"`)."""

    def __init__(self) -> None:
        super().__init__()
        self.rows: list[list[tuple[str, int]]] = []
        self.header: list[str] = []
        self._cell: list[str] | None = None
        self._span = 1
        self._in_head = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "thead":
            self._in_head = True
        elif tag == "tr" and not self._in_head:
            self.rows.append([])
        elif tag in ("td", "th"):
            self._cell, self._span = [], int(attrs.get("colspan") or 1)

    def handle_endtag(self, tag):
        if tag == "thead":
            self._in_head = False
        elif tag in ("td", "th") and self._cell is not None:
            text = html.unescape("".join(self._cell)).strip()
            if tag == "th":
                self.header.append(text)
            else:
                self.rows[-1].append((text, self._span))
            self._cell = None

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)


def _hoy_table(at: AppTest) -> pd.DataFrame:
    """Bloque 1 de Hoy: una fila por atleta; `_span` es el mensaje unico de una fila bloqueada."""
    source = next((str(m.value) for m in at.markdown if 'data-table="hoy-carga-semanal"' in str(m.value)), None)
    if source is None:
        raise AssertionError("No esta la tabla del Bloque 1 de Hoy")
    parser = _HoyTableParser()
    parser.feed(source)
    records = []
    for cells in parser.rows:
        record: dict[str, object] = {"_span": None}
        index = 0
        for text, span in cells:
            if span > 1:
                record["_span"] = text
                for column in parser.header[index : index + span]:
                    record[column] = None
            else:
                record[parser.header[index]] = text
            index += span
        records.append(record)
    return pd.DataFrame(records, columns=[*parser.header, "_span"], dtype=object).where(lambda f: f.notna(), None)


class _ContractCase(unittest.TestCase):
    """AppTest sobre un store sintetico con el reloj congelado; PDF profe y readout por atleta."""

    NOW = NOW
    ATHLETES: tuple[str, ...] = ()

    @classmethod
    def _seed(cls, local_store) -> None:
        raise NotImplementedError

    @classmethod
    def setUpClass(cls) -> None:
        cls._stack = ExitStack()
        cls._original_store = os.environ.get("THRESHOLD_STORE_DIR")
        cls.tmp = TMP_ROOT / uuid.uuid4().hex[:8]
        store = cls.tmp / "store"
        store.mkdir(parents=True)
        os.environ["THRESHOLD_STORE_DIR"] = str(store)
        import local_store

        importlib.reload(local_store)
        cls._seed(local_store)

        cls._stack.enter_context(frozen_app_now(cls.NOW))
        cls.journeys: dict[str, dict] = {}
        import modules.journey_component as journey_component

        def _record(journey, *args, **kwargs):
            cls.journeys[str(journey.get("athlete"))] = journey

        cls._stack.enter_context(mock.patch.object(journey_component, "render_athlete_journey", _record))
        cls.at = AppTest.from_file(str(APP_PY), default_timeout=300)
        cls.at.run()
        assert not cls.at.exception, cls.at.exception
        state = {key: cls.at.session_state[key] for key in (
            "jump_df", "rpe_df", "wellness_df", "completion_df", "raw_df", "maxes_df", "acwr_dict", "mono_dict",
            "weekly_summaries", "athlete_profile_df", "rep_load_df",
        ) if key in cls.at.session_state}
        cls.state = state
        cls.readout = {name: rg.athlete_load_readout(dict(state), name) for name in cls.ATHLETES}
        cls.pdf: dict[str, list[str]] = {}
        from pypdf import PdfReader

        for name in cls.ATHLETES:
            pdf = rg.generate_visual_report_pdf(dict(state), name, "profe")
            cls.pdf[name] = [_plain(page.extract_text() or "") for page in PdfReader(BytesIO(pdf)).pages]

    @classmethod
    def tearDownClass(cls) -> None:
        cls._stack.close()
        if cls._original_store is None:
            os.environ.pop("THRESHOLD_STORE_DIR", None)
        else:
            os.environ["THRESHOLD_STORE_DIR"] = cls._original_store
        shutil.rmtree(cls.tmp, ignore_errors=True)
        if TMP_ROOT.exists() and not any(TMP_ROOT.iterdir()):
            TMP_ROOT.rmdir()

    # ── navegacion ────────────────────────────────────────────────────
    def _view(self, name: str) -> None:
        nav = next(bg for bg in self.at.button_group if bg.label == "Vista principal")
        nav.set_value(name).run()
        self.assertFalse(self.at.exception, self.at.exception)

    def _athlete_tab(self, athlete: str, tab: str) -> None:
        self._view("Atleta")
        self.at.selectbox(key="atleta_sel").set_value(athlete).run()
        self.at.session_state["atleta_tab"] = tab
        self.at.run()
        self.assertFalse(self.at.exception, self.at.exception)

    def _pdf_exec(self, athlete: str) -> str:
        return next(page for page in self.pdf[athlete] if "cobertura / calidad" in page)

    def _pdf_annex(self, athlete: str) -> str:
        """Pagina del anexo de carga + la siguiente (la lectura final puede pasar de pagina)."""
        pages = self.pdf[athlete]
        index = next(i for i, page in enumerate(pages) if "tolerancia de carga" in page)
        return " ".join(pages[index : index + 2])

    def _hoy_week_row(self, athlete: str, week_label: str) -> pd.Series:
        week = pd.Timestamp(pd.to_datetime(str(week_label).split(" - ")[0], dayfirst=True))
        self._view("Hoy")
        self.at.selectbox(key="decision_week").set_value(week).run()
        self.assertFalse(self.at.exception, self.at.exception)
        return _row(_hoy_table(self.at), athlete)

    def _assert_hoy_current_row(self, row: pd.Series, readout: dict) -> None:
        """Semana en curso: un solo mensaje si esta bloqueado (= linea "Carga:" del PDF); sin monotonia."""
        if row["_span"]:
            self.assertTrue(readout["acwr"]["gated"] or readout["block"].code)
            self.assertEqual(row["_span"], readout["load_line"])
            self.assertEqual(sum(str(value).count(readout["load_line"]) for value in row.values), 1)
            return
        self.assertEqual(row["ACWR EWMA (contexto)"], readout["acwr"]["display"])
        self.assertEqual(row["Lectura de carga (PDF)"], readout["load_line"])
        self.assertEqual((row["Monotonía"], row["Strain"]), (rg.MONOTONY_OPEN_WEEK_TEXT,) * 2)

    def _assert_hoy_closed_row(self, row: pd.Series, readout: dict) -> None:
        """Semana cerrada: monotonia/strain del anexo; sin proyecciones."""
        cells = " ".join(str(value) for value in row.values if value is not None)
        self.assertNotIn("estable desde", cells)
        self.assertNotIn("ACWR desde ~", cells)
        self.assertNotIn("Registrá tu RPE", cells)
        if row["_span"]:
            self.assertIn(readout["monotony_text"], row["_span"])
        else:
            self.assertEqual(row["Monotonía"], readout["monotony_text"])
            self.assertEqual(row["Strain"], readout["strain_text"])

    def _carga_card(self) -> str:
        """La tarjeta "Lectura de carga" de Atleta > Carga y bienestar (texto plano)."""
        for element in self.at.markdown:
            text = _plain(element.value)
            if text.startswith("lectura de carga carga "):
                return text[len("lectura de carga carga "):]
        raise AssertionError("No esta la tarjeta Lectura de carga")


class _GenericChecks:
    """Contrato dashboard = PDF que vale para cualquier store (usa `self.ATHLETES`)."""

    def test_readout_is_what_the_pdf_prints(self) -> None:
        for athlete in self.ATHLETES:
            with self.subTest(athlete=athlete):
                readout = self.readout[athlete]
                executive = self._pdf_exec(athlete)
                annex = self._pdf_annex(athlete)
                self.assertIn(_plain(readout["registration_text"]), executive)
                self.assertEqual(executive.count("- carga:"), 1, executive)
                self.assertIn(_plain(f"Carga: {readout['load_line']}"), executive)
                self.assertIn(_plain(f"Carga: {readout['load_line']}"), self.pdf[athlete][1])
                self.assertIn(_plain(readout["acwr_text"]), annex)
                self.assertIn(_plain(f"Monotonía {readout['monotony_text']}"), annex)
                self.assertIn(_plain(f"Strain {readout['strain_text']}"), annex)
                self.assertIn(_plain(readout["final_reading"]), annex)

    def test_atleta_resumen_card(self) -> None:
        for athlete in self.ATHLETES:
            with self.subTest(athlete=athlete):
                self._athlete_tab(athlete, "Resumen")
                text, readout = _texts(self.at), self.readout[athlete]
                self.assertIn(_plain(f"ACWR EWMA (contexto): {readout['acwr']['text']}"), text)
                self.assertIn(_plain(f"Registro: {readout['registration_text']}"), text)
                self.assertIn(_plain(f"Carga: {readout['load_line']}"), text)

    def test_atleta_carga_y_bienestar(self) -> None:
        for athlete in self.ATHLETES:
            with self.subTest(athlete=athlete):
                self._athlete_tab(athlete, "Carga y bienestar")
                readout = self.readout[athlete]
                metrics = {str(m.label): str(m.value) for m in self.at.metric}
                # st.metric muestra el numero o "No calc."; el texto entero va en el caption.
                for label, key in (("Monotonía (sem)", "monotony_text"), ("Strain (sem)", "strain_text")):
                    value = readout[key]
                    expected = value if value.replace(".", "", 1).isdigit() else "No calc."
                    self.assertEqual(metrics[label], expected)
                text = _texts(self.at)
                self.assertIn(
                    _plain(f"Monotonía: {readout['monotony_text']} · Strain: {readout['strain_text']}"), text
                )
                self.assertIn(_plain(readout["registration_text"]), text)
                self.assertIn(_plain(f"ACWR EWMA: {readout['acwr']['text']}"), text)
                # La tarjeta "Lectura de carga" dice lo mismo que la linea "Carga:" del PDF.
                self.assertEqual(self._carga_card(), _plain(readout["load_line"]))
                if readout["register_text"]:
                    self.assertIn(_plain(readout["register_text"]), text)

    def test_atleta_recorrido(self) -> None:
        for athlete in self.ATHLETES:
            with self.subTest(athlete=athlete):
                self._athlete_tab(athlete, "Recorrido")
                journey, readout = self.journeys[athlete], self.readout[athlete]
                load = next(step for step in journey["steps"] if step["id"] == "carga")
                nodes = {node["label"]: node["value"] for node in load["nodes"]}
                self.assertEqual(nodes["ACWR"], readout["acwr"]["display"])
                self.assertIn(f"Carga: {readout['load_line']}", load["lines"])
                self.assertIn(f"ACWR EWMA: {readout['acwr_text']}.", load["lines"])
                rpe = readout["registration"].rpe
                self.assertTrue(any(line.startswith(f"RPE registrado en {rpe.pct:.0f}% ") for line in load["lines"]))

    def test_equipo_carga_del_grupo(self) -> None:
        self._view("Equipo")
        self.at.session_state["equipo_tab"] = "Carga del grupo"
        self.at.run()
        self.assertFalse(self.at.exception, self.at.exception)
        table = _table_with(self.at, "Lectura de carga")
        for athlete in self.ATHLETES:
            with self.subTest(athlete=athlete):
                readout, row = self.readout[athlete], _row(table, athlete)
                self.assertEqual(row["RPE 28 d"], f"{readout['rpe_pct']:.0f}%")
                self.assertEqual(row["Bienestar 28 d"], f"{readout['wellness_pct']:.0f}%")
                self.assertEqual(row["ACWR EWMA (contexto)"], readout["acwr_text"])
                self.assertEqual(row["Monotonía"], readout["monotony_text"])
                self.assertEqual(row["Strain"], readout["strain_text"])
                self.assertEqual(row["Lectura de carga"], readout["load_line"])


class DashboardLoadContractTest(_GenericChecks, _ContractCase):
    ATHLETES = ATHLETES

    @classmethod
    def _seed(cls, local_store) -> None:
        cut_raw, cut_rpe = _cut_frames()
        local_store.save_dataset("jump_df", _raw_takes())
        local_store.save_dataset("athlete_profile_df", _profiles())
        local_store.save_dataset("rpe_df", pd.concat([_rpe(), cut_rpe], ignore_index=True))
        local_store.save_dataset("raw_df", pd.concat([_raw(), cut_raw], ignore_index=True))
        local_store.save_dataset("wellness_df", _wellness())

    # ── PDF: el payload es lo que se imprime ──────────────────────────
    # ── Hoy ───────────────────────────────────────────────────────────
    def test_hoy_registration_kpi(self) -> None:
        self._view("Hoy")
        table = _table_with(self.at, "Para ver su carga")
        for athlete in ATHLETES:
            with self.subTest(athlete=athlete):
                readout, row = self.readout[athlete], _row(table, athlete)
                self.assertEqual(row["RPE %"], round(readout["rpe_pct"], 0))
                self.assertEqual(row["Bienestar %"], round(readout["wellness_pct"], 0))
        self.assertEqual(_row(table, CUT)["Para ver su carga"], INACTIVE)

    def test_hoy_weekly_block_current_week(self) -> None:
        self._view("Hoy")
        # El selector arranca en la ultima semana cerrada: se elige la en curso.
        box = self.at.selectbox(key="decision_week")
        box.select_index(next(i for i, label in enumerate(box.options) if "en curso" in str(label))).run()
        self.assertFalse(self.at.exception, self.at.exception)
        table = _hoy_table(self.at)
        for athlete in (COHORT, LOW):  # Mateo no entreno esta semana: no tiene fila.
            with self.subTest(athlete=athlete):
                self._assert_hoy_current_row(_row(table, athlete), self.readout[athlete])
        self.assertTrue(table[table["Atleta"].astype(str).str.startswith(CUT)].empty)

    def test_hoy_weekly_block_in_the_pdf_week(self) -> None:
        """Monotonia/strain de Hoy en la semana analizada del PDF == anexo; semana cerrada sin proyeccion."""
        for athlete in ATHLETES:
            with self.subTest(athlete=athlete):
                readout = self.readout[athlete]
                row = self._hoy_week_row(athlete, readout["week_label"])
                self._assert_hoy_closed_row(row, readout)
        self._view("Hoy")
        self.at.selectbox(key="decision_week").set_value(self.at.selectbox(key="decision_week").options[0]).run()

    # ── Atleta ────────────────────────────────────────────────────────
    # ── Equipo ────────────────────────────────────────────────────────
    def test_equipo_tabs_render_without_form_error(self) -> None:
        """Equipo > Mapa y cuadrantes / Carga del grupo / Rankings sin excepciones.

        El "st.button() can't be used in an st.form()" que aparecio en un smoke
        test (PR #59) no es de la app ni de AppTest: ese script hacia
        `from app import EQUIPO_TABS`, que ejecuta app.py entero como modulo
        fuera del runner (sidebar y su st.form incluidos) y deja el contexto
        del form colgado en el hilo; la corrida siguiente fallaba en el primer
        st.button del sidebar. Verificado tambien en el navegador (editar y
        guardar metas, exclusiones, cambiar de pestana): sin errores. Los tests
        no deben importar app.py; se navega con AppTest.
        """
        self._view("Equipo")
        for tab in ("Mapa y cuadrantes", "Carga del grupo", "Rankings"):
            with self.subTest(tab=tab):
                self.at.session_state["equipo_tab"] = tab
                self.at.run()
                self.assertFalse(self.at.exception, self.at.exception)

    # ── Mateo: dejo de entrenar ───────────────────────────────────────
    def test_mateo_single_load_line_without_projection(self) -> None:
        readout = self.readout[CUT]
        self.assertEqual(readout["load_line"], f"{INACTIVE}.")
        self.assertEqual(readout["register_text"], "")
        self.assertTrue(readout["acwr"]["display"].startswith("ACWR al 06/11: "))
        pdf = " ".join(self.pdf[CUT])
        self.assertNotIn("no evaluable", pdf)
        self.assertNotIn("registra tu rpe", pdf)
        self.assertNotIn("estable desde", pdf)
        self.assertEqual(self._pdf_exec(CUT).count("- carga:"), 1)
        for page in (self.pdf[CUT][1], self._pdf_exec(CUT), self._pdf_annex(CUT)):
            self.assertIn(_plain(INACTIVE), page)
        from modules import athlete_journey as aj

        journey = aj.build_athlete_journey(rg.professional_summary_readings(dict(self.state), CUT, today=NOW.normalize()))
        hoy = next(step for step in journey["steps"] if step["id"] == "hoy")
        self.assertIn(f"Carga: {INACTIVE}.", hoy["lines"])
        self.assertFalse(any("Registrá tu RPE" in line for line in hoy["lines"]))


if __name__ == "__main__":
    unittest.main()
