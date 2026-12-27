import json
import os
import tempfile
from unittest import TestCase

from lutris.straycat import minecraft


def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as out:
        out.write(data if isinstance(data, str) else json.dumps(data))


class TestMinecraftInstances(TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = self.temp.name
        self.pack = os.path.join(self.root, "curseforge", "Instances", "Pack")
        _write(
            os.path.join(self.pack, "minecraftinstance.json"),
            {"name": "My Pack", "gameVersion": "1.20.1", "baseModLoader": {"name": "fabric-0.19.3-1.20.1"}},
        )

    def test_finds_any_letter_case_and_skips_folders_without_a_manifest(self):
        os.makedirs(os.path.join(self.root, "curseforge", "Instances", "Unfinished"))
        found = minecraft.find_instances([self.root])
        self.assertEqual([(i.name, i.loader, i.loader_version) for i in found], [("My Pack", "fabric", "0.19.3")])

    def test_prepare_links_the_folder_and_keeps_user_settings(self):
        data = os.path.join(self.root, "prism")
        instance = minecraft.find_instances([self.root])[0]
        instance_id = minecraft.prepare(instance, data)
        target = os.path.join(data, "instances", instance_id)
        self.assertEqual(os.path.realpath(os.path.join(target, "minecraft")), os.path.realpath(self.pack))
        _write(os.path.join(target, "instance.cfg"), "mine")
        instance.loader_version = "0.20.0"
        minecraft.prepare(instance, data)
        with open(os.path.join(target, "instance.cfg"), encoding="utf-8") as cfg:
            self.assertEqual(cfg.read(), "mine")
        with open(os.path.join(target, "mmc-pack.json"), encoding="utf-8") as pack:
            versions = {c["uid"]: c["version"] for c in json.load(pack)["components"]}
        self.assertEqual(versions["net.fabricmc.fabric-loader"], "0.20.0")
        # The linked instance is not listed a second time
        self.assertEqual(len(minecraft.find_instances([self.root])), 1)
