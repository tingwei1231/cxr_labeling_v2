import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from storage import Store


class Start(unittest.TestCase):
    def test_start_guards(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            Store(root)
            log = root / "calls"
            docker = root / "docker"
            docker.write_text("""#!/bin/sh
case "$1" in
info) exit 0 ;;
inspect) echo "$INFO" ;;
start) echo "$2" >> "$LOG" ;;
*) exit 1 ;;
esac
""")
            curl = root / "curl"
            curl.write_text("#!/bin/sh\nexit 0\n")
            for exe in (docker, curl):
                exe.chmod(0o700)
            baseline = 'abc sha256:db59febc6c47abc exited {"8000/tcp":[{"HostIp":"127.0.0.1","HostPort":"8000"}]}'

            def invoke(info):
                env = dict(os.environ, INFO=info, LOG=str(log), CLINICAL_WORK=directory,
                           PATH=directory + os.pathsep + os.environ["PATH"])
                return subprocess.run(["bash", "deployment/start-gb10.sh"], env=env,
                                      capture_output=True, timeout=5).returncode

            self.assertNotEqual(invoke(baseline.replace("127.0.0.1", "0.0.0.0")), 0)
            self.assertNotEqual(invoke(baseline.replace("db59", "abcd")), 0)
            self.assertEqual(invoke(baseline.replace("exited", "running")), 0)
            self.assertFalse(log.exists())
            self.assertEqual(invoke(baseline), 0)
            self.assertEqual(log.read_text(), "abc\n")
            db = Store(root).connect()
            try:
                db.execute("INSERT INTO jobs VALUES ('j','{}','PENDING','t','t',NULL)")
                db.commit()
            finally:
                db.close()
            self.assertNotEqual(invoke(baseline), 0)
            self.assertEqual(log.read_text(), "abc\n")
