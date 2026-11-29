#!/usr/bin/python3
# SPDX-License-Identifier: LGPL-2.1-or-later

import base64
import importlib.util
import pathlib
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

spec = importlib.util.spec_from_file_location("install_machine", pathlib.Path(__file__).resolve().parents[1] / "src/scripts/install_machine.py")
install_machine = importlib.util.module_from_spec(spec)
spec.loader.exec_module(install_machine)


class TestCloudInit(unittest.TestCase):
    def test_yaml_files_and_cleanup(self):
        user_data = "#cloud-config\nhostname: test\n"
        network_config = "version: 2\nethernets: {}\n"
        for encoded in (False, True):
            with self.subTest(encoded=encoded):
                args = {"sourceType": "cloud", "type": "install", "startVm": False, "cloudInitMode": "yaml"}
                for key, value in (("cloudInitUserData", user_data), ("cloudInitNetworkConfig", network_config)):
                    args[key + "B64" if encoded else key] = base64.b64encode(value.encode()).decode() if encoded else value
                with install_machine.prepare_cloud_init(args) as params:
                    self.assertEqual(params[0], "--cloud-init")
                    options = dict(option.split("=", 1) for option in params[1].split(","))
                    paths = [pathlib.Path(options[key]) for key in ("user-data", "network-config")]
                    self.assertEqual([path.read_text() for path in paths], [user_data, network_config])
                self.assertTrue(all(not path.exists() for path in paths))

    def test_generated_and_non_cloud(self):
        args = {"sourceType": "cloud", "type": "create", "startVm": True,
                "userLogin": "alice", "userPassword": "", "rootPassword": "", "sshKeys": ["ssh-ed25519 key"]}
        with install_machine.prepare_cloud_init(args) as params:
            path = pathlib.Path(params[1].split("=", 1)[1])
            self.assertIn("  - name: alice\n", path.read_text())
            self.assertIn("      - ssh-ed25519 key\n", path.read_text())
        self.assertFalse(path.exists())
        args["sourceType"] = "url"
        with install_machine.prepare_cloud_init(args) as params:
            self.assertEqual(params, [])

    def test_invalid_encoded_yaml(self):
        args = {"sourceType": "cloud", "type": "install", "startVm": False,
                "cloudInitMode": "yaml", "cloudInitUserDataB64": "!!!"}
        with self.assertRaisesRegex(ValueError, "Invalid cloud-init user-data"):
            with install_machine.prepare_cloud_init(args):
                pass

    def test_create_args_include_cpu_and_pool(self):
        args = {"sourceType": "cloud", "type": "create", "startVm": True, "cloudInitMode": "yaml",
                "cloudInitUserData": "#cloud-config\n", "connectionName": "system", "os": "fedora",
                "memorySize": 1024, "vmName": "example", "storagePool": "NewVolumeQCOW2",
                "newStoragePool": "other", "storageSize": 10, "source": "/tmp/image.qcow2",
                "vcpu": 2, "unattended": False}
        with patch.object(install_machine, "prepare_graphics_params", return_value=[]):
            with install_machine.prepare_virt_install_params(args) as params:
                self.assertIn("pool=other,size=10,format=qcow2,backing_store=/tmp/image.qcow2", params)
                self.assertEqual(params[params.index("--vcpus") + 1], "2")
                self.assertNotIn("network-config=", params[params.index("--cloud-init") + 1])

    def test_edit_metadata_roundtrip(self):
        args = {"type": "create", "startVm": False, "sourceType": "cloud", "source": "image&.qcow2",
                "os": "fedora", "cloudInitMode": "yaml", "cloudInitUserData": "#cloud-config\nhostname: test\n",
                "cloudInitNetworkConfig": "version: 2\n", "rootPassword": "", "userLogin": "",
                "userPassword": "", "extraArguments": "", "connectionName": "system"}
        xml = []

        def capture_virsh(connection, command, path):
            xml.append(pathlib.Path(path).read_text())

        with patch.object(install_machine, "args", args, create=True), patch.object(install_machine, "virsh", capture_virsh):
            install_machine.inject_metadata("<domain/>")
        metadata = ET.fromstring(xml[0]).find("metadata/{https://github.com/cockpit-project/cockpit-machines}data")
        ns = "{https://github.com/cockpit-project/cockpit-machines}"
        self.assertEqual(metadata.findtext(ns + "install_source"), args["source"])
        retry = {"sourceType": "cloud", "type": "install", "startVm": False,
                 "cloudInitMode": metadata.findtext(ns + "cloud_init_mode"),
                 "cloudInitUserDataB64": metadata.findtext(ns + "cloud_init_user_data_b64"),
                 "cloudInitNetworkConfigB64": metadata.findtext(ns + "cloud_init_network_config_b64")}
        with install_machine.prepare_cloud_init(retry) as params:
            options = dict(option.split("=", 1) for option in params[1].split(","))
            self.assertEqual(pathlib.Path(options["user-data"]).read_text(), args["cloudInitUserData"])
            self.assertEqual(pathlib.Path(options["network-config"]).read_text(), args["cloudInitNetworkConfig"])


if __name__ == "__main__":
    unittest.main()
