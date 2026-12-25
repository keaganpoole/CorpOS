"""Build and inspect the private plugin ZIP locally. Does not install or publish it."""
import argparse
import json
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import yaml

ROOT = Path(__file__).resolve().parents[1] / "plugin" / "nodemere-demo"
SKILL = "prepare-nodemere-demo"
FILES = ("plugin.json", "mcp.json", "assets/nodemere.svg", f"skills/{SKILL}/SKILL.md")


def package(path):
    if path.suffix != ".zip" or path.is_relative_to(ROOT):
        raise ValueError("Choose a ZIP destination outside the plugin directory.")
    with ZipFile(path, "x") as archive:
        for name in FILES:
            entry = ROOT / name
            if entry.resolve() != entry or not entry.is_file():
                raise ValueError(name)
            archive.writestr(ZipInfo(name), entry.read_bytes(), compress_type=ZIP_DEFLATED)
    with ZipFile(path) as archive:
        assert tuple(archive.namelist()) == FILES and archive.testzip() is None
        manifest = json.loads(archive.read("plugin.json"))
        assert manifest["name"] == ROOT.name
        interface = manifest["extensions"]["com.openai"]["interface"]
        assert len(interface["shortDescription"]) <= 30
        assert interface["composerIcon"] == interface["logo"] == "./assets/nodemere.svg"
        icon = ElementTree.fromstring(archive.read(FILES[2]))
        width, height = map(float, icon.attrib["viewBox"].split()[-2:])
        assert width == height and width >= 48
        servers = json.loads(archive.read("mcp.json"))["mcpServers"]
        assert list(servers) == [ROOT.name]
        server = servers[ROOT.name]
        assert server["type"] == "streamable-http"
        assert server["url"] == "https://grpgmhhtmfiwukncucaq.supabase.co/functions/v1/nodemere-demo"
        auth = server["extensions"]["com.openai"]["auth"]
        assert auth["type"] == "oauth" and auth["client"] == {"mode": "dcr"}
        skill = archive.read(FILES[3]).decode("utf8")
        meta = yaml.safe_load(skill.split("---", 2)[1])
        assert meta["name"] == SKILL and meta["description"]
        for op in ("readiness", "contacts", "research", "inspect", "preview", "apply", "receptionists_catalog",
                   "receptionists_status", "receptionists_prepare"):
            assert "demo_" + op in skill
        print(interface["displayName"], manifest["version"], path, archive.namelist())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    package(parser.parse_args().destination.resolve())
