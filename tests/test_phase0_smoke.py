from __future__ import annotations

import importlib
import os
import shutil
import unittest
import uuid
import zipfile
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

import pandas as pd
from openpyxl import Workbook

from charts.load_charts import chart_volume_by_tag
from modules import data_loader
from modules.force_time_analysis import (
    get_force_time_points,
    get_rfd_points,
    select_force_time_test_row,
    summarize_force_time_test,
)
from modules.jump_analysis import _records_to_jump_df


class NamedBytesIO(BytesIO):
    def __init__(self, data: bytes, name: str):
        super().__init__(data)
        self.name = name


def _column_letter(index: int) -> str:
    result = ""
    while index > 0:
        index, remainder = divmod(index - 1, 26)
        result = chr(65 + remainder) + result
    return result


def _build_minimal_xlsx(rows: list[list[object]]) -> bytes:
    shared_strings: list[str] = []
    shared_lookup: dict[str, int] = {}

    def shared_index(value: str) -> int:
        if value not in shared_lookup:
            shared_lookup[value] = len(shared_strings)
            shared_strings.append(value)
        return shared_lookup[value]

    sheet_rows: list[str] = []
    for row_number, row in enumerate(rows, start=1):
        cells: list[str] = []
        for column_number, value in enumerate(row, start=1):
            cell_ref = f"{_column_letter(column_number)}{row_number}"
            if value in (None, ""):
                cells.append(f'<c r="{cell_ref}"/>')
            elif isinstance(value, (int, float)) and not isinstance(value, bool):
                cells.append(f'<c r="{cell_ref}"><v>{value}</v></c>')
            else:
                idx = shared_index(str(value))
                cells.append(f'<c r="{cell_ref}" t="s"><v>{idx}</v></c>')
        sheet_rows.append(f'<row r="{row_number}">{"".join(cells)}</row>')

    shared_strings_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        f'count="{len(shared_strings)}" uniqueCount="{len(shared_strings)}">'
        + "".join(f"<si><t>{escape(text)}</t></si>" for text in shared_strings)
        + "</sst>"
    )
    worksheet_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f"<sheetData>{''.join(sheet_rows)}</sheetData>"
        "</worksheet>"
    )

    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as workbook:
        workbook.writestr("xl/sharedStrings.xml", shared_strings_xml)
        workbook.writestr("xl/worksheets/sheet1.xml", worksheet_xml)
    return buffer.getvalue()


def _questionnaire_bytes(mode: str) -> bytes:
    if mode == "rpe":
        rows = [
            ["Name", "RPE", "Time"],
            ["Juan Perez", ""],
            ["Apr 02, 2026", "7", "60"],
            ["Maria Gomez", ""],
            ["Apr 03, 2026", "5", "45"],
        ]
    else:
        rows = [
            ["Name", "Sleep", "Stress", "Soreness"],
            ["Juan Perez", ""],
            ["Apr 02, 2026", "4", "3", "2"],
            ["Maria Gomez", ""],
            ["Apr 03, 2026", "5", "2", "1"],
        ]
    return _build_minimal_xlsx(rows)


def _forceplate_bytes() -> bytes:
    rows = [
        ["Metric", "Rep 1", "Rep 2"],
        ["Height Jump (cm)", 38.2, 39.1],
        ["RSI", 1.45, 1.61],
        ["Concentric Time (ms)", 505, 490],
        ["Propulsive Max Force (N)", 1810, 1840],
        ["Propulsive Relative Impulse (N*s/Kg)", 2.21, 2.35],
        ["Landing Max Force (N)", 3120, 3205],
        ["Landing Asymmetry Max Force (%)", 4.2, 3.8],
        ["Stabilization Time (ms)", 1180, 1125],
    ]
    return _build_minimal_xlsx(rows)


def _forceplate_bytes_with_mistrigger_rep() -> bytes:
    # Replica un caso real: el atleta se bajo de la plataforma antes de
    # tiempo en el rep 2, que quedo con altura/vuelo casi nulos y un tiempo
    # concentrico falsamente rapido (50ms). Sin filtro de reps invalidos,
    # ese "50" ganaria como mejor tiempo concentrico (agg="min").
    rows = [
        ["Metric", "Rep 1", "Rep 2", "Rep 3", "Rep 4"],
        ["Height Jump (cm)", 26.29, 0.08, 24.27, 23.80],
        ["Flight Time (ms)", 472, 27, 443, 426],
        ["Concentric Time (ms)", 380, 50, 418, 406],
        ["Propulsive Max Force (N)", 1461.19, 1480.80, 1490.61, 1461.19],
    ]
    return _build_minimal_xlsx(rows)


def _imtp_involution_bytes() -> bytes:
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "IMTP Summary"
    worksheet.append(["References", "Rep 1"])
    rows = [
        ("Time Max Force (s)", 2.63),
        ("Time Pull (s)", 3.00),
        ("RFD at 50 (N/s)", 1260),
        ("RFD at 100 (N/s)", 2558),
        ("RFD at 150 (N/s)", 3411),
        ("RFD at 250 (N/s)", 4493),
        ("Force At 50 (N)", 1172),
        ("Force At 100 (N)", 1364),
        ("Force At 150 (N)", 1620),
        ("Force At 200 (N)", 1957),
        ("Force At 250 (N)", 2232),
        ("Force Max (N)", 3385),
        ("Force Avg (N)", 2993),
        ("Force Left Max (N)", 1731),
        ("Force Right Max (N)", 1653),
        ("Asimmetry (%)", 4.5),
        ("Pre-tension (N)", 1109),
    ]
    for label, value in rows:
        worksheet.append([label, value])

    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _csv_bytes(text: str) -> bytes:
    return text.strip().encode("utf-8")


def _chart_theme() -> dict:
    return {
        "colors": {
            "navy": "#0D3C5E",
            "steel": "#134263",
            "blue": "#6E8C9F",
            "green": "#6F8F78",
            "yellow": "#C4A464",
            "orange": "#B56B73",
            "gray": "#7A8690",
            "muted": "#7A8690",
        },
        "layout": {},
        "grid": "rgba(0,0,0,0.1)",
        "grid_soft": "rgba(0,0,0,0.06)",
        "legend": {},
    }


@contextmanager
def isolated_store():
    original_store = os.environ.get("THRESHOLD_STORE_DIR")
    tmp_root = Path(__file__).resolve().parents[1] / ".test_tmp" / f"phase0_{uuid.uuid4().hex}"
    try:
        tmp_root.mkdir(parents=True, exist_ok=True)
        store_dir = tmp_root / "store"
        os.environ["THRESHOLD_STORE_DIR"] = str(store_dir)
        import local_store as local_store_module

        local_store_module = importlib.reload(local_store_module)
        local_store_module.LEGACY_STORE_DIR = tmp_root / "legacy-default"
        yield local_store_module, tmp_root
    finally:
        if original_store is None:
            os.environ.pop("THRESHOLD_STORE_DIR", None)
        else:
            os.environ["THRESHOLD_STORE_DIR"] = original_store
        import local_store as local_store_module

        importlib.reload(local_store_module)
        if tmp_root.exists():
            shutil.rmtree(tmp_root, ignore_errors=True)


class Phase0SmokeTest(unittest.TestCase):
    def test_jump_records_compute_eur_as_ratio(self):
        jump_df = _records_to_jump_df(
            [
                {"Athlete": "Ana Lopez", "Date": pd.Timestamp("2026-04-03"), "CMJ_cm": 35},
                {"Athlete": "Ana Lopez", "Date": pd.Timestamp("2026-04-03"), "SJ_cm": 30},
            ]
        )

        self.assertEqual(len(jump_df), 1)
        self.assertAlmostEqual(float(jump_df.loc[0, "EUR"]), 1.167, places=3)
        self.assertNotIn(16.7, jump_df["EUR"].tolist())

    def test_jump_history_read_normalizes_legacy_eur_percentages(self):
        with isolated_store() as (local_store, _):
            local_store._ensure_store_dir()
            pd.DataFrame(
                [
                    {
                        "Athlete": "Ana Lopez",
                        "Date": "2026-04-03",
                        "EUR": 16.7,
                        "DRI": 1.6,
                        "IMTP_N": 1820,
                    }
                ]
            ).to_csv(local_store.STORE_DIR / "evaluations_history.csv", index=False)

            loaded = local_store.read_full_dataset("jump_df")
            recent_state = local_store.load_recent_state()
            recent_jump_df = recent_state["jump_df"]

            self.assertEqual(len(loaded), 1)
            self.assertAlmostEqual(float(loaded.loc[0, "EUR"]), 1.167, places=3)
            self.assertEqual(loaded.loc[0, "NM_Profile"], "Reactivo")
            self.assertNotIn(16.7, loaded["EUR"].tolist())
            self.assertIsNotNone(recent_jump_df)
            self.assertAlmostEqual(float(recent_jump_df.loc[0, "EUR"]), 1.167, places=3)

    def test_load_recent_state_keeps_full_jump_history(self):
        with isolated_store() as (local_store, _):
            local_store.save_dataset(
                "jump_df",
                pd.DataFrame(
                    [
                        {"Athlete": "Ana Lopez", "Date": "2025-12-01", "CMJ_cm": 35, "SJ_cm": 30},
                        {"Athlete": "Ana Lopez", "Date": "2026-04-12", "CMJ_cm": 36, "SJ_cm": 31},
                    ]
                ),
            )
            local_store.save_dataset(
                "rpe_df",
                pd.DataFrame(
                    [
                        {"Athlete": "Ana Lopez", "Date": "2025-12-01", "RPE": 7, "Duration_min": 60, "sRPE": 420},
                        {"Athlete": "Ana Lopez", "Date": "2026-04-12", "RPE": 6, "Duration_min": 50, "sRPE": 300},
                    ]
                ),
            )

            recent_state = local_store.load_recent_state()
            recent_jump_df = recent_state["jump_df"]
            recent_rpe_df = recent_state["rpe_df"]

            self.assertIsNotNone(recent_jump_df)
            self.assertEqual(len(recent_jump_df), 2)
            self.assertEqual(
                sorted(pd.to_datetime(recent_jump_df["Date"]).dt.strftime("%Y-%m-%d").tolist()),
                ["2025-12-01", "2026-04-12"],
            )
            self.assertIsNotNone(recent_rpe_df)
            self.assertEqual(len(recent_rpe_df), 2)

    def test_parsers_accept_valid_exports(self):
        rpe_df = data_loader.parse_xlsx_questionnaire(
            _questionnaire_bytes("rpe"),
            mode="rpe",
            filename="questionnaire-report.xlsx",
        )
        wellness_df = data_loader.parse_xlsx_questionnaire(
            _questionnaire_bytes("wellness"),
            mode="wellness",
            filename="questionnaire-report_wellness.xlsx",
        )
        completion_df = data_loader.parse_completion_report(
            NamedBytesIO(
                _csv_bytes(
                    """
                    Date,Assigned,Completed,Athlete
                    2026-04-02,10,9,Juan Perez
                    2026-04-03,8,8,Maria Gomez
                    """
                ),
                "completion.csv",
            )
        )
        rep_load_df = data_loader.parse_rep_load_report(
            NamedBytesIO(
                _csv_bytes(
                    """
                    Date,Rep Count (Completed),Load (Completed),Exercise Name,Athlete
                    2026-04-02,5,80,Back Squat,Juan Perez
                    2026-04-03,3,95,Trap Bar Deadlift,Maria Gomez
                    """
                ),
                "rep_load.csv",
            )
        )
        raw_df = data_loader.parse_raw_workouts(
            NamedBytesIO(
                _csv_bytes(
                    """
                    Assigned Date,Result,Reps,Tags,Athlete
                    2026-04-02,80,5,Dominante de Rodilla,Juan Perez
                    2026-04-03,65,6,Empuje Horizontal,Maria Gomez
                    """
                ),
                "raw_workouts.csv",
            )
        )
        maxes_df = data_loader.parse_maxes_health(
            NamedBytesIO(
                _csv_bytes(
                    """
                    Added Date,Max Value,Exercise Name,Athlete
                    2026-04-02,110,Back Squat,Juan Perez
                    2026-04-03,95,Bench Press,Maria Gomez
                    """
                ),
                "maxes.csv",
            )
        )
        forceplate_record = data_loader.parse_forceplate_file(
            _forceplate_bytes(),
            "CMJ",
            filename="cmj.xlsx",
        )

        self.assertEqual(len(rpe_df), 2)
        self.assertIn("sRPE", rpe_df.columns)
        self.assertEqual(len(wellness_df), 2)
        self.assertIn("Wellness_Score", wellness_df.columns)
        self.assertTrue(completion_df["Pct"].notna().all())
        self.assertIn("Load_kg", rep_load_df.columns)
        self.assertIn("Volume_Load", raw_df.columns)
        self.assertIn("Volume_Load_legacy", raw_df.columns)
        self.assertIn("Volume_Load_kg", raw_df.columns)
        self.assertIn("Contacts", raw_df.columns)
        self.assertIn("Exposures", raw_df.columns)
        self.assertIn("stimulus_category", raw_df.columns)
        self.assertIn("Max Value", maxes_df.columns)
        self.assertIn("CMJ_cm", forceplate_record)
        self.assertIn("CMJ_propulsive_PF_N", forceplate_record)
        self.assertIn("CMJ_rel_impulse", forceplate_record)
        self.assertIn("CMJ_landing_force_N", forceplate_record)
        self.assertIn("CMJ_landing_asym_pct", forceplate_record)
        self.assertIn("CMJ_stabilization_ms", forceplate_record)

    def test_parse_questionnaire_raw_csv_builds_rpe_and_wellness_from_question_ids(self):
        ts_day_1 = int(pd.Timestamp("2026-04-10 07:00:00").timestamp())
        ts_day_1_pm = int(pd.Timestamp("2026-04-10 17:30:00").timestamp())
        ts_day_2 = int(pd.Timestamp("2026-04-11 08:15:00").timestamp())
        raw_csv = f"""
First Name,Last Name,User ID,External ID,Response ID,Assigned Workout ID,Question,Question ID,Question Abbreviation,Result,Timestamp Complete
Exequiel,Heredia Garcia,1,,10,9001,Cuanto te costo la sesion,103496,RPE,7,{ts_day_1}
Exequiel,Heredia Garcia,1,,11,9001,Cuanto duro la sesion,103497,Time,60,{ts_day_1}
Exequiel,Heredia Garcia,1,,12,9001,Sue&ntilde;o,103219,Sue&ntilde;o,8,{ts_day_1}
Exequiel,Heredia Garcia,1,,13,9001,Estr&eacute;s,103227,Estr&eacute;s,2,{ts_day_1}
Exequiel,Heredia Garcia,1,,14,9001,Dolor,103498,RPE,3,{ts_day_1}
Exequiel,Heredia Garcia,1,,15,9002,Cuanto te costo la sesion,103496,RPE,5,{ts_day_1_pm}
Exequiel,Heredia Garcia,1,,16,9002,Cuanto duro la sesion,103497,Time,45,{ts_day_1_pm}
Exequiel,Heredia Garcia,1,,17,9003,Cuanto te costo la sesion,103496,RPE,6,{ts_day_2}
Exequiel,Heredia Garcia,1,,18,9003,Cuanto duro la sesion,103497,Time,50,{ts_day_2}
Exequiel,Heredia Garcia,1,,19,9003,Ignorar,999999,Other,99,{ts_day_2}
"""
        rpe_df, wellness_df = data_loader.parse_questionnaire_raw_csv(
            NamedBytesIO(_csv_bytes(raw_csv), "questionnaire_raw.csv")
        )

        self.assertEqual(
            list(rpe_df.columns),
            ["Date", "Athlete", "RPE", "Duration_min", "sRPE"],
        )
        self.assertEqual(
            list(wellness_df.columns),
            ["Date", "Athlete", "Sueno_hs", "Estres", "Dolor", "Wellness_Score"],
        )
        self.assertEqual(len(rpe_df), 2)
        self.assertEqual(len(wellness_df), 1)
        self.assertEqual(rpe_df.loc[0, "Athlete"], "Exequiel Heredia Garcia")
        # Dos sesiones el 10/04 (7x60 y 5x45): la carga del dia es la suma
        # (420 + 225 = 645 UA en 105 min, RPE ponderado 645/105). Antes se
        # esperaba el promedio (6 x 52.5 = 315), la mitad de la carga real.
        self.assertAlmostEqual(float(rpe_df.loc[0, "RPE"]), 645.0 / 105.0, places=2)
        self.assertAlmostEqual(float(rpe_df.loc[0, "Duration_min"]), 105.0, places=2)
        self.assertAlmostEqual(float(rpe_df.loc[0, "sRPE"]), 645.0, places=2)
        self.assertAlmostEqual(float(wellness_df.loc[0, "Dolor"]), 3.0, places=2)
        self.assertAlmostEqual(float(wellness_df.loc[0, "Wellness_Score"]), 23.0, places=2)

    def test_parse_forceplate_file_drops_mistrigger_rep_before_aggregating(self):
        record = data_loader.parse_forceplate_file(
            _forceplate_bytes_with_mistrigger_rep(),
            "SJ",
            filename="sj.xlsx",
        )

        # El rep 2 (mistrigger) queda afuera: la altura sigue siendo el
        # maximo real, y el tiempo concentrico "ganador" es el genuino
        # (380ms), no el falso 50ms del rep invalido.
        self.assertEqual(record["SJ_cm"], 26.29)
        self.assertEqual(record["SJ_conc_ms"], 380)
        self.assertEqual(record["SJ_cm_reps"], [26.29, 24.27, 23.80])
        self.assertEqual(record["SJ_conc_ms_reps"], [380, 418, 406])

    def test_parse_forceplate_file_keeps_all_reps_if_every_rep_looks_invalid(self):
        rows = [
            ["Metric", "Rep 1", "Rep 2"],
            ["Height Jump (cm)", 0.2, 0.3],
            ["Flight Time (ms)", 20, 25],
            ["Concentric Time (ms)", 300, 310],
        ]
        record = data_loader.parse_forceplate_file(
            _build_minimal_xlsx(rows),
            "SJ",
            filename="sj.xlsx",
        )

        # Si "invalidar" dejaria 0 reps, se conservan todos: mejor un dato
        # ruidoso que borrar el test entero.
        self.assertEqual(record["SJ_cm_reps"], [0.2, 0.3])

    def test_parse_forceplate_file_supports_imtp_involution_summary_exports(self):
        record = data_loader.parse_forceplate_file(
            _imtp_involution_bytes(),
            "IMTP",
            filename="imtp.xlsx",
        )

        expected_fields = {
            "IMTP_N",
            "IMTP_avg_N",
            "IMTP_force_L_N",
            "IMTP_force_R_N",
            "IMTP_asym_pct",
            "IMTP_pretension",
            "IMTP_time_max_s",
            "IMTP_time_pull_s",
            "IMTP_force_50_N",
            "IMTP_force_100_N",
            "IMTP_force_150_N",
            "IMTP_force_200_N",
            "IMTP_force_250_N",
            "IMTP_rfd_50_N_s",
            "IMTP_rfd_100_N_s",
            "IMTP_rfd_150_N_s",
            "IMTP_rfd_250_N_s",
        }

        self.assertEqual(record["test_type"], "IMTP")
        self.assertTrue(expected_fields.issubset(record.keys()))
        self.assertNotIn("IMTP_rfd_200_N_s", record)

        record["Athlete"] = "Juan Perez"
        record["Date"] = pd.Timestamp("2026-04-03")
        jump_df = _records_to_jump_df([record])

        self.assertEqual(len(jump_df), 1)
        self.assertTrue(expected_fields.issubset(jump_df.columns))
        self.assertNotIn("IMTP_rfd_200_N_s", jump_df.columns)
        self.assertEqual(float(jump_df.iloc[0]["IMTP_force_100_N"]), 1364.0)
        self.assertEqual(float(jump_df.iloc[0]["IMTP_rfd_250_N_s"]), 4493.0)

    def test_imtp_involution_smoke_flow_reaches_summary_and_points_without_rfd_200(self):
        record = data_loader.parse_forceplate_file(
            _imtp_involution_bytes(),
            "IMTP",
            filename="imtp.xlsx",
        )
        record["Athlete"] = "Juan Perez"
        record["Date"] = pd.Timestamp("2026-04-03")

        jump_df = _records_to_jump_df([record])
        self.assertEqual(len(jump_df), 1)

        summary = summarize_force_time_test(jump_df.iloc[0], test_id="imtp")
        force_labels = [point["label"] for point in get_force_time_points(summary)]
        rfd_labels = [point["label"] for point in get_rfd_points(summary)]

        self.assertTrue(summary["has_valid_force_time"])
        self.assertTrue(summary["has_valid_rfd"])
        self.assertEqual(force_labels, ["50 ms", "100 ms", "150 ms", "200 ms", "250 ms", "Peak"])
        self.assertEqual(rfd_labels, ["RFD 50", "RFD 100", "RFD 150", "RFD 250"])
        self.assertNotIn("RFD 200", rfd_labels)
        self.assertNotIn("IMTP_rfd_200_N_s", jump_df.columns)

    def test_imtp_force_time_round_trip_remains_renderable_without_iso_or_body_mass(self):
        record = data_loader.parse_forceplate_file(
            _imtp_involution_bytes(),
            "IMTP",
            filename="imtp.xlsx",
        )
        record["Athlete"] = "Juan Perez"
        record["Date"] = pd.Timestamp("2026-04-03")
        record.pop("BW_kg", None)

        jump_df = _records_to_jump_df([record])
        with isolated_store() as (local_store, _tmp_root):
            local_store.save_dataset("jump_df", jump_df)
            loaded = local_store.read_full_dataset("jump_df")
            imtp_row = select_force_time_test_row(
                loaded[loaded["Athlete"] == "Juan Perez"],
                test_id="imtp",
                selected_date="2026-04-03",
            )
            imtp_summary = summarize_force_time_test(imtp_row, test_id="imtp")
            iso_summary = summarize_force_time_test(imtp_row, test_id="iso_push_hamstring")

            self.assertIsNotNone(imtp_row)
            self.assertTrue(imtp_summary["has_valid_force_time"])
            self.assertIn("IMTP_force_100_N", loaded.columns)
            self.assertIn("IMTP_force_200_N", loaded.columns)
            self.assertIn("IMTP_force_250_N", loaded.columns)
            self.assertIn("IMTP_rfd_250_N_s", loaded.columns)
            self.assertNotIn("IMTP_rfd_200_N_s", loaded.columns)
            self.assertFalse(iso_summary["has_valid_force_time"])

    def test_parse_forceplate_file_supports_iso_push_hamstring_involution_summary_exports(self):
        record = data_loader.parse_forceplate_file(
            _imtp_involution_bytes(),
            "iso_push_hamstring",
            filename="iso_push_hamstring.xlsx",
        )

        expected_fields = {
            "ISO_HAM_N",
            "ISO_HAM_avg_N",
            "ISO_HAM_force_L_N",
            "ISO_HAM_force_R_N",
            "ISO_HAM_asym_pct",
            "ISO_HAM_pretension",
            "ISO_HAM_time_max_s",
            "ISO_HAM_time_pull_s",
            "ISO_HAM_force_50_N",
            "ISO_HAM_force_100_N",
            "ISO_HAM_force_150_N",
            "ISO_HAM_force_200_N",
            "ISO_HAM_force_250_N",
            "ISO_HAM_rfd_50_N_s",
            "ISO_HAM_rfd_100_N_s",
            "ISO_HAM_rfd_150_N_s",
            "ISO_HAM_rfd_250_N_s",
        }

        self.assertEqual(record["test_type"], "ISO_PUSH_HAMSTRING")
        self.assertTrue(expected_fields.issubset(record.keys()))
        self.assertNotIn("ISO_HAM_rfd_200_N_s", record)

        record["Athlete"] = "Juan Perez"
        record["Date"] = pd.Timestamp("2026-04-04")
        jump_df = _records_to_jump_df([record])

        self.assertEqual(len(jump_df), 1)
        self.assertTrue(expected_fields.issubset(jump_df.columns))
        self.assertNotIn("ISO_HAM_rfd_200_N_s", jump_df.columns)
        self.assertEqual(float(jump_df.iloc[0]["ISO_HAM_force_100_N"]), 1364.0)
        self.assertEqual(float(jump_df.iloc[0]["ISO_HAM_rfd_250_N_s"]), 4493.0)

    def test_iso_push_hamstring_smoke_flow_reaches_summary_and_points_without_rfd_200(self):
        record = data_loader.parse_forceplate_file(
            _imtp_involution_bytes(),
            "iso_push_hamstring",
            filename="iso_push_hamstring.xlsx",
        )
        record["Athlete"] = "Juan Perez"
        record["Date"] = pd.Timestamp("2026-04-04")

        jump_df = _records_to_jump_df([record])
        self.assertEqual(len(jump_df), 1)

        summary = summarize_force_time_test(jump_df.iloc[0], test_id="iso_push_hamstring")
        force_labels = [point["label"] for point in get_force_time_points(summary)]
        rfd_labels = [point["label"] for point in get_rfd_points(summary)]

        self.assertEqual(summary["display_name"], "ISO Push Hip-Hamstring Bilateral")
        self.assertTrue(summary["has_valid_force_time"])
        self.assertTrue(summary["has_valid_rfd"])
        self.assertEqual(force_labels, ["50 ms", "100 ms", "150 ms", "200 ms", "250 ms", "Peak"])
        self.assertEqual(rfd_labels, ["RFD 50", "RFD 100", "RFD 150", "RFD 250"])
        self.assertNotIn("RFD 200", rfd_labels)
        self.assertNotIn("ISO_HAM_rfd_200_N_s", jump_df.columns)

    def test_same_day_iso_push_record_merges_additively_without_overwriting_primary_metrics(self):
        primary_record = {
            "Athlete": "Juan Perez",
            "Date": pd.Timestamp("2026-04-04"),
            "test_type": "CMJ",
            "CMJ_cm": 36,
            "SJ_cm": 31,
            "DJ_cm": 27,
            "DJ_tc_ms": 210,
            "IMTP_N": 3200,
            "BW_kg": 80,
        }
        iso_record = data_loader.parse_forceplate_file(
            _imtp_involution_bytes(),
            "iso_push_hamstring",
            filename="iso_push_hamstring.xlsx",
        )
        iso_record["Athlete"] = "Juan Perez"
        iso_record["Date"] = pd.Timestamp("2026-04-04")

        jump_df = _records_to_jump_df([primary_record, iso_record])

        self.assertEqual(len(jump_df), 1)
        self.assertEqual(float(jump_df.iloc[0]["CMJ_cm"]), 36.0)
        self.assertEqual(float(jump_df.iloc[0]["IMTP_relPF"]), 40.0)
        self.assertEqual(float(jump_df.iloc[0]["ISO_HAM_force_100_N"]), 1364.0)
        self.assertNotIn("ISO_HAM_rfd_200_N_s", jump_df.columns)

    def test_iso_ham_fields_survive_local_store_round_trip_without_imtp(self):
        jump_df = _records_to_jump_df(
            [
                {
                    "Athlete": "Juan Perez",
                    "Date": pd.Timestamp("2026-04-10"),
                    "test_type": "CMJ",
                    "CMJ_cm": 36,
                    "SJ_cm": 31,
                    "DJ_cm": 27,
                    "DJ_tc_ms": 210,
                    "BW_kg": 80,
                },
                {
                    "Athlete": "Juan Perez",
                    "Date": pd.Timestamp("2026-04-10"),
                    "test_type": "ISO_PUSH_HAMSTRING",
                    "ISO_HAM_N": 1280,
                    "ISO_HAM_force_100_N": 455,
                    "ISO_HAM_force_200_N": 785,
                    "ISO_HAM_force_250_N": 930,
                },
            ]
        )

        with isolated_store() as (local_store, _tmp_root):
            local_store.save_dataset("jump_df", jump_df)
            loaded = local_store.read_full_dataset("jump_df")
            iso_row = select_force_time_test_row(
                loaded[loaded["Athlete"] == "Juan Perez"],
                test_id="iso_push_hamstring",
                selected_date="2026-04-10",
            )
            iso_summary = summarize_force_time_test(iso_row, test_id="iso_push_hamstring")

            self.assertTrue(any(column.startswith("ISO_HAM") for column in loaded.columns))
            self.assertIsNotNone(iso_row)
            self.assertTrue(iso_summary["has_valid_force_time"])
            self.assertFalse(summarize_force_time_test(iso_row, test_id="imtp")["has_valid_force_time"])

    def test_raw_workouts_reimport_dedupes_by_athlete_date_exercise_and_set_number(self):
        raw_file = NamedBytesIO(
            _csv_bytes(
                """
                Assigned Date,Result,Reps,Tags,Athlete,Exercise Name,Set Number
                2026-04-02,80,5,Dominante de Rodilla,Juan Perez,Back Squat,1
                2026-04-02,82,5,Dominante de Rodilla,Juan Perez,Back Squat,2
                """
            ),
            "raw_workouts.csv",
        )
        raw_df = data_loader.parse_raw_workouts(raw_file)

        self.assertIn("Exercise Name", raw_df.columns)
        self.assertIn("Set Number", raw_df.columns)

        import local_store

        deduped = local_store._dedupe_dataset_frame(
            pd.concat([raw_df, raw_df], ignore_index=True),
            "raw_df",
        )

        self.assertEqual(len(deduped), 2)
        self.assertEqual(deduped["Set Number"].nunique(), 2)
        self.assertEqual(deduped["Exercise Name"].dropna().iloc[0], "Back Squat")

    def test_raw_workouts_split_external_load_by_stimulus(self):
        raw_df = data_loader.parse_raw_workouts(
            NamedBytesIO(
                _csv_bytes(
                    """
                    Assigned Date,Result,Reps,Sets,Duration (s),Tags,Athlete,Exercise
                    2026-04-02,80,5,4,,Dominante de Rodilla,Juan Perez,Back Squat
                    2026-04-03,60,3,3,,DLO,Juan Perez,Hang Clean
                    2026-04-04,,24,6,,Jump_Plyo,Juan Perez,Pogo
                    2026-04-05,,12,4,,Catch_Landing,Juan Perez,Drop Catch
                    2026-04-05,10,6,1,,UnknownTag,Juan Perez,10m + COD 90° + 5m
                    2026-04-06,1500,1,3,30,Iso_Overcoming,Juan Perez,Mid Thigh Pull Hold
                    2026-04-07,,12,4,,Core,Juan Perez,Dead Bug
                    2026-04-08,,10,2,,Stretch MMII,Juan Perez,Hip Mobility
                    2026-04-09,0,6,3,,Empuje Horizontal,Juan Perez,Bench Press
                    2026-04-10,40,0,3,,Empuje Vertical,Juan Perez,Push Press
                    2026-04-11,20,8,3,,ju,Juan Perez,Dirty Tag
                    2026-04-12,15,10,3,,UnknownTag,Juan Perez,Unknown Drill
                    """
                ),
                "raw_workouts.csv",
            )
        )

        strength_row = raw_df[raw_df["Tags"] == "Dominante de Rodilla"].iloc[0]
        dlo_row = raw_df[raw_df["Tags"] == "DLO"].iloc[0]
        plyo_row = raw_df[raw_df["Tags"] == "Jump_Plyo"].iloc[0]
        sprint_row = raw_df[raw_df["Exercise"] == "10m + COD 90° + 5m"].iloc[0]
        iso_row = raw_df[raw_df["Tags"] == "Iso_Overcoming"].iloc[0]
        core_row = raw_df[raw_df["Tags"] == "Core"].iloc[0]
        mobility_row = raw_df[raw_df["Tags"] == "Stretch MMII"].iloc[0]
        invalid_row = raw_df[raw_df["Tags"] == "ju"].iloc[0]
        untagged_row = raw_df[raw_df["Exercise"] == "Unknown Drill"].iloc[0]

        self.assertEqual(strength_row["stimulus_category"], "strength_loaded")
        self.assertEqual(strength_row["Category"], "Dominante de Rodilla")
        self.assertAlmostEqual(float(strength_row["Volume_Load_kg"]), 400.0, places=3)
        self.assertTrue(pd.isna(raw_df[raw_df["Tags"] == "Empuje Horizontal"].iloc[0]["Volume_Load_kg"]))
        self.assertEqual(dlo_row["stimulus_category"], "olympic_derivatives")
        self.assertEqual(float(dlo_row["Exposures"]), 3.0)
        self.assertEqual(plyo_row["stimulus_category"], "plyo_jump")
        self.assertEqual(float(plyo_row["Contacts"]), 24.0)
        self.assertEqual(sprint_row["stimulus_category"], "sprint_cod")
        self.assertEqual(float(sprint_row["Exposures"]), 6.0)
        self.assertEqual(float(sprint_row["Distance_m"]), 60.0)
        self.assertEqual(iso_row["stimulus_category"], "iso")
        self.assertEqual(float(iso_row["Exposures"]), 30.0)
        self.assertEqual(core_row["stimulus_category"], "core_stability")
        self.assertEqual(float(core_row["Exposures"]), 4.0)
        self.assertEqual(mobility_row["stimulus_category"], "mobility_prehab")
        self.assertEqual(float(mobility_row["Exposures"]), 2.0)
        self.assertTrue(bool(invalid_row["is_invalid"]))
        self.assertTrue(bool(untagged_row["is_untagged"]))

        quality_df = data_loader.summarize_raw_workouts_quality(raw_df)
        issues = set(quality_df["Detalle"].tolist())
        self.assertIn('Tag invalido ("ju")', issues)
        self.assertIn("Filas sin tag clasificado", issues)
        self.assertIn("Result = 0 en strength_loaded", issues)
        self.assertIn("Reps = 0", issues)

    def test_classify_exercise_uses_specificity_and_keywords(self):
        cases = [
            ("", "10m + COD 90° + 5m", "sprint_cod"),
            ("", "Barbell Hip Thrust", "strength_loaded"),
            # Nordic y Copenhagen son prehab por nombre (decision oct/2026).
            ("", "Nordic Hamstring Curl", "mobility_prehab"),
            ("", "Barbell Back Squat ISO-Hold", "iso"),
            ("", "Hang High Pull (Snatch Grip)", "olympic_derivatives"),
            ("", "Box Jump", "plyo_jump"),
            ("", "Barbell Split Squat Drop Catch", "landing_mechanics"),
            ("", "90-90 Hip Stretch", "mobility_prehab"),
            ("", "Alternating Deadbug", "core_stability"),
            ("Dominante de Rodilla/Iso_Yielding", "Back Squat", "iso"),
        ]

        for tag, exercise_name, expected in cases:
            with self.subTest(tag=tag, exercise_name=exercise_name):
                self.assertEqual(data_loader.classify_exercise(tag, exercise_name), expected)

    def test_volume_panel_uses_new_external_load_columns(self):
        raw_df = data_loader.parse_raw_workouts(
            NamedBytesIO(
                _csv_bytes(
                    """
                    Assigned Date,Result,Reps,Sets,Tags,Athlete,Exercise
                    2026-04-02,80,5,4,Dominante de Rodilla,Juan Perez,Back Squat
                    2026-04-03,,20,5,Jump_Plyo,Juan Perez,Pogo
                    2026-04-04,60,3,3,DLO,Juan Perez,Hang Clean
                    2026-04-05,10,6,1,,Juan Perez,10m + COD 90° + 5m
                    """
                ),
                "raw_workouts.csv",
            )
        )

        figure = chart_volume_by_tag(raw_df, "Juan Perez", theme=_chart_theme())
        trace_names = {trace.name for trace in figure.data}
        annotation_texts = [annotation.text for annotation in figure.layout.annotations]

        # Fuerza se grafica por patron de movimiento (etiqueta canonica), no
        # por el texto crudo del tag.
        self.assertIn("Dominante de rodilla", trace_names)
        # PR U: la pliometria se apila por clase del catalogo, no por tag.
        self.assertIn("Reactivo extensivo", trace_names)
        self.assertNotIn("Jump_Plyo", trace_names)
        self.assertIn("DLO", trace_names)
        self.assertIn("Sprint / COD", trace_names)
        self.assertTrue(any("Fuerza con carga" in text for text in annotation_texts))
        self.assertTrue(any("Pliometria y aterrizajes" in text for text in annotation_texts))
        self.assertTrue(any("Sprint / COD" in text for text in annotation_texts))

    def test_volume_panel_accepts_prepared_raw_workouts_without_changing_output(self):
        raw_df = pd.DataFrame(
            [
                {
                    "Assigned Date": "2026-04-02",
                    "Result": 80,
                    "Reps": 5,
                    "Sets": 4,
                    "Tags": "Dominante de Rodilla",
                    "Athlete": "Juan Perez",
                    "Exercise": "Back Squat",
                },
                {
                    "Assigned Date": "2026-04-03",
                    "Result": None,
                    "Reps": 20,
                    "Sets": 5,
                    "Tags": "Jump_Plyo",
                    "Athlete": "Juan Perez",
                    "Exercise": "Pogo",
                },
                {
                    "Assigned Date": "2026-04-04",
                    "Result": 60,
                    "Reps": 3,
                    "Sets": 3,
                    "Tags": "DLO",
                    "Athlete": "Juan Perez",
                    "Exercise": "Hang Clean",
                },
                {
                    "Assigned Date": "2026-04-05",
                    "Result": 10,
                    "Reps": 6,
                    "Sets": 1,
                    "Tags": "",
                    "Athlete": "Juan Perez",
                    "Exercise": "10m + COD 90 + 5m",
                },
            ]
        )
        prepared_raw_df = data_loader.prepare_raw_workouts_df(raw_df)

        raw_figure = chart_volume_by_tag(raw_df, "Juan Perez", theme=_chart_theme())
        prepared_figure = chart_volume_by_tag(prepared_raw_df, "Juan Perez", theme=_chart_theme())

        self.assertEqual([trace.name for trace in raw_figure.data], [trace.name for trace in prepared_figure.data])
        for raw_trace, prepared_trace in zip(raw_figure.data, prepared_figure.data):
            self.assertEqual([str(value) for value in raw_trace.x], [str(value) for value in prepared_trace.x])
            self.assertEqual(list(raw_trace.y), list(prepared_trace.y))

        self.assertEqual(
            [annotation.text for annotation in raw_figure.layout.annotations],
            [annotation.text for annotation in prepared_figure.layout.annotations],
        )

    def test_invalid_extensions_raise_clear_errors(self):
        with self.assertRaisesRegex(ValueError, r"Completion Report: formato no soportado"):
            data_loader.parse_completion_report(
                NamedBytesIO(_csv_bytes("Date,Assigned,Completed\n2026-04-02,10,9\n"), "completion.xlsx")
            )

        with self.assertRaisesRegex(ValueError, r"RPE \+ Tiempo: formato no soportado"):
            data_loader.parse_xlsx_questionnaire(
                _questionnaire_bytes("rpe"),
                mode="rpe",
                filename="questionnaire-report.csv",
            )

    def test_store_pipeline_and_recent_state_smoke(self):
        with isolated_store() as (local_store, _tmp_root):
            rpe_df = data_loader.parse_xlsx_questionnaire(
                _questionnaire_bytes("rpe"),
                mode="rpe",
                filename="questionnaire-report.xlsx",
            )
            wellness_df = data_loader.parse_xlsx_questionnaire(
                _questionnaire_bytes("wellness"),
                mode="wellness",
                filename="questionnaire-report_wellness.xlsx",
            )
            completion_df = data_loader.parse_completion_report(
                NamedBytesIO(
                    _csv_bytes(
                        """
                        Date,Assigned,Completed,Athlete
                        2026-04-02,10,9,Juan Perez
                        2026-04-03,8,8,Maria Gomez
                        """
                    ),
                    "completion.csv",
                )
            )
            rep_load_df = data_loader.parse_rep_load_report(
                NamedBytesIO(
                    _csv_bytes(
                        """
                        Date,Rep Count (Completed),Load (Completed),Exercise Name,Athlete
                        2026-04-02,5,80,Back Squat,Juan Perez
                        2026-04-03,3,95,Trap Bar Deadlift,Maria Gomez
                        """
                    ),
                    "rep_load.csv",
                )
            )
            raw_df = data_loader.parse_raw_workouts(
                NamedBytesIO(
                    _csv_bytes(
                        """
                        Assigned Date,Result,Reps,Tags,Athlete
                        2026-04-02,80,5,Dominante de Rodilla,Juan Perez
                        2026-04-03,65,6,Empuje Horizontal,Maria Gomez
                        """
                    ),
                    "raw_workouts.csv",
                )
            )
            maxes_df = data_loader.parse_maxes_health(
                NamedBytesIO(
                    _csv_bytes(
                        """
                        Added Date,Max Value,Exercise Name,Athlete
                        2026-04-02,110,Back Squat,Juan Perez
                        2026-04-03,95,Bench Press,Maria Gomez
                        """
                    ),
                    "maxes.csv",
                )
            )
            jump_record = data_loader.parse_forceplate_file(
                _forceplate_bytes(),
                "CMJ",
                filename="cmj.xlsx",
            )
            jump_record["Athlete"] = "Juan Perez"
            jump_record["Date"] = pd.Timestamp("2026-04-03")
            jump_df = _records_to_jump_df([jump_record])

            local_store.save_dataset("rpe_df", rpe_df)
            local_store.save_dataset("wellness_df", wellness_df)
            local_store.save_dataset("completion_df", completion_df)
            local_store.save_dataset("rep_load_df", rep_load_df)
            local_store.save_dataset("raw_df", raw_df)
            local_store.save_dataset("maxes_df", maxes_df)
            local_store.save_dataset("jump_df", jump_df)

            state = local_store.load_recent_state()
            summaries = local_store.build_dataset_summaries(state)
            datasets = {row["Dataset"] for row in summaries}

            self.assertTrue({"RPE + Tiempo", "Wellness", "Completion", "Rep/Load (legacy opcional)", "Raw Workouts", "Maxes", "Evaluaciones"}.issubset(datasets))
            self.assertEqual(sorted(local_store.load_athlete_registry()), ["Juan Perez", "Maria Gomez"])

    def test_legacy_store_migration_copies_existing_files(self):
        with isolated_store() as (local_store, tmp_root):
            legacy_dir = tmp_root / "legacy-store"
            legacy_dir.mkdir(parents=True, exist_ok=True)

            pd.DataFrame(
                {
                    "Date": ["2026-04-02"],
                    "Athlete": ["Juan Perez"],
                    "RPE": [7],
                    "Duration_min": [60],
                    "sRPE": [420],
                }
            ).to_csv(legacy_dir / "rpe_history.csv", index=False)
            pd.DataFrame({"Athlete": ["Juan Perez"]}).to_csv(legacy_dir / "athletes.csv", index=False)

            local_store.LEGACY_STORE_DIR = legacy_dir
            local_store._ensure_store_dir()

            self.assertTrue((local_store.STORE_DIR / "rpe_history.csv").exists())
            self.assertEqual(local_store.load_athlete_registry(), ["Juan Perez"])


if __name__ == "__main__":
    unittest.main()
