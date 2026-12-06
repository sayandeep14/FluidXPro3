"""The `service` block keyword (FLUID_SPEC.md section 2; classes.fx3 7b)."""

from __future__ import annotations

from fl_helpers import Recorder, codes, project, reply, run_build

from fluidc.reader import read

SHOP = """app Shop
    A tiny shop.

target python

uses
    sqlite database in ":memory:"

service Inventory
    Keeps the stock counts in the database.
    to stock of (item) -> number

on start
    Print the stock of pens.
"""

INVENTORY = """import Db;
import Json;
function[<>|<Db>] @provides @fails(IOError, DbError) appDb = Function() {
    Db db = Db.open(":memory:")?;
    db.exec("create table stock (item text, qty int)")?;
    db.exec("insert into stock values ('pen', 5)")?;
    return db;
}

class @service Inventory = Class() {
    Db db;
    function[<string>|<int>] @fails(DbError) stockOf = Function(string item) {
        map<string, Json>? row = this.db.queryOne("select qty from stock where item = ?", [item])?;
        if (row == none) { return 0; }
        return row["qty"].asInt() ?? 0;
    }
}"""

MAIN = """function[<>|<>] @entry main = Function() {
    print(service(Inventory).stockOf("pen") ?? -1);
}"""


def test_service_is_a_block_keyword():
    doc = read(SHOP.replace("service Inventory", "component Inventory"), "shop.fluid")
    b = next(b for b in doc.blocks if b.keyword == "service")
    assert b.id == "service Inventory"


def test_a_service_block_builds(tmp_path):
    f = project(tmp_path, SHOP)
    rec = Recorder([reply(blocks=[{"id": "service Inventory", "fx3": INVENTORY}, {"id": "on start", "fx3": MAIN}],
                          assumptions=[], questions=[], guarantees=[], custom_keys=[], unsupported=[])])
    res = run_build(f, rec)
    assert res.ok, [m.render() for m in res.report.messages]
    assert "class @service Inventory" in res.fx3_text
    # the model is told what a service block is
    assert "`service Name`" in rec.made[0].system and "service(Name)" in rec.made[0].system
    assert "FL" not in "".join(c for c in codes(res) if c.startswith("FL1"))
