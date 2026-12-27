import pytest

from clinguard import ingest, pipeline
from conftest import write_folder


def load(folder):
    return ingest.load(pipeline.connect(), str(folder))


def test_missing_file_is_named(tmp_path):
    folder = write_folder(tmp_path)
    (folder / "conditions.csv").unlink()
    with pytest.raises(ingest.DataError, match="conditions.csv"):
        load(folder)


def test_missing_column_is_named(tmp_path):
    folder = write_folder(tmp_path)
    (folder / "observations.csv").write_text("DATE,PATIENT\n", encoding="utf-8")
    with pytest.raises(ingest.DataError, match="UNITS"):
        load(folder)


def test_broken_csv_error_does_not_show_the_row(tmp_path):
    folder = write_folder(tmp_path)
    with open(folder / "conditions.csv", "a", encoding="utf-8") as file:
        file.write("PRIVATE-VALUE,too,few\n")
    with pytest.raises(ingest.DataError) as error:
        load(folder)
    assert "conditions.csv" in str(error.value)
    assert "PRIVATE-VALUE" not in str(error.value)


def test_extra_columns_and_column_order_do_not_matter(tmp_path):
    folder = write_folder(tmp_path)
    (folder / "conditions.csv").write_text(
        "CODE,DESCRIPTION,START,STOP,ENCOUNTER,PATIENT,EXTRA\n1,x,2010-01-01,,,test-patient-a,y\n",
        encoding="utf-8")
    con = pipeline.connect()
    assert ingest.load(con, str(folder))["conditions"]["rows"] == 1
    assert con.execute("SELECT CODE, PATIENT FROM raw_conditions").fetchone() == ("1", "test-patient-a")
