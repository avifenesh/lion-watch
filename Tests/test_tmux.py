"""Real tmux transport on a private socket, with a local line-reader as the target TUI."""

import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Backend"))
from sessions import pane_entry, pane_list, read_session, send_tmux


@unittest.skipUnless(shutil.which("tmux") and shutil.which("clang"), "tmux and clang needed")
class TmuxTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir="/tmp")
        self.root = Path(self.tmp.name)
        self.label = "leo-fixture-" + uuid.uuid4().hex[:12]
        self.path = self.root / self.label
        self.cli = ["tmux", "-S", str(self.path), "-f", "/dev/null"]
        # Never expose a synthetic prompt to a running monitor or scan an owner's panes.
        self.sockets = patch("sessions.tmux_sockets", return_value=[self.path])
        self.sockets.start()
        self.addCleanup(self.sockets.stop)
        self.dest = self.root / "delivered"
        src = self.root / "reader.c"
        src.write_text(r"""#include <stdio.h>
#include <string.h>
int main(int argc, char **argv) {
    char input[1024]={};
    printf("%s\n> ", argc > 2 ? argv[2] : "Which color for the title?");
    fflush(stdout);
    if (fgets(input,sizeof(input),stdin)) {
        FILE *f=fopen(argv[1],"w");
        fputs(input,f);
        fclose(f);
    }
    printf("%s\n> ", argc > 3 ? argv[3] : "Received."); fflush(stdout);
    if (fgets(input,sizeof(input),stdin) && argc > 3) {
        FILE *f=fopen(argv[1],"a");
        fputs(input,f);
        fclose(f);
        printf("Both tests passed.\n> "); fflush(stdout);
        fgets(input,sizeof(input),stdin);
    }
    return 0;
}""")
        self.bin = self.root / "aider"
        subprocess.run(["clang", "-O1", str(src), "-o", str(self.bin)], check=True)

    def tearDown(self):
        subprocess.run(
            self.cli + ["kill-server"], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
        if self.path.is_socket() and self.path.lstat().st_uid == os.getuid():
            self.path.unlink(missing_ok=True)
        self.tmp.cleanup()
        self.sockets.stop()

    def launch(self, *argv):
        subprocess.run(
            self.cli + ["new-session", "-d", "-s", "fixture", "-x", "120", "-y", "36", *argv], check=True
        )
        for _ in range(40):
            rows = pane_list(self.path)
            if rows:
                info = pane_entry(self.path, rows[0], "local")
                if info["writable"] or info.get("pasteOnly"):
                    return info
            time.sleep(0.04)
        self.fail("Test agent didn't start: " + str(rows))

    def test_inspect_submit_and_reject_repeat(self):
        row = self.launch(str(self.bin), str(self.dest))
        self.assertEqual(row["state"], "question")
        self.assertIn("Which color", read_session("local", row))
        text = 'A blue title with "quotes" and $literal; symbols — שלום'
        note = send_tmux("local", row, text)
        self.assertIn("Submitted", note)
        for _ in range(20):
            if self.dest.exists():
                break
            time.sleep(0.04)
        self.assertEqual(self.dest.read_text(), text + "\n")
        with self.assertRaises(ValueError):
            send_tmux("local", row, "Second message")

    def test_replaced_pane_and_draft(self):
        row = self.launch(str(self.bin), str(self.dest))
        subprocess.run(self.cli + ["send-keys", "-t", row["paneID"], "-l", "Owner typing"], check=True)
        time.sleep(0.07)
        with self.assertRaises(ValueError):
            send_tmux("local", row, "Do not send")
        self.assertFalse(self.dest.exists())

    def test_cancel_after_paste_leaves_draft(self):
        row = self.launch(str(self.bin), str(self.dest))
        steps = []

        def stop():
            if steps:
                raise ValueError("Cancelled")
            steps.append("pasted")

        with self.assertRaisesRegex(ValueError, "Cancelled"):
            send_tmux("local", dict(row, scoped=True), "Blue", automatic=True, before_submit=stop)
        self.assertFalse(self.dest.exists())
        self.assertIn("> Blue", read_session("local", row))

    def test_never_submit_shell(self):
        row = self.launch("/bin/bash", "--noprofile", "--norc")
        self.assertFalse(row["writable"])
        self.assertTrue(row["pasteOnly"])
        with self.assertRaises(ValueError):
            send_tmux("local", row, "echo rejected")
        with self.assertRaises(ValueError):
            send_tmux("local", row, "echo rejected", True, True)
        with self.assertRaises(ValueError):
            send_tmux("local", row, "echo one\necho two", False, True)
        self.assertIn("draft", send_tmux("local", row, "echo silent", False, True))
        time.sleep(0.1)
        pane = read_session("local", row)
        self.assertEqual(pane.count("silent"), 1, pane)

    def test_no_control_or_slash_commands(self):
        row = self.launch(str(self.bin), str(self.dest))
        for text in ["/quit", "!run", "\tbad", "a\nb", "\x1b[A", "A" * 900]:
            with self.assertRaises(ValueError):
                send_tmux("local", row, text)
        self.assertFalse(self.dest.exists())


if __name__ == "__main__":
    unittest.main()
