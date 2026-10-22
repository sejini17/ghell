"""정책 층 회귀 테스트: python3 -m unittest discover tests"""
import os
import unittest

from ghell import config, policy

H = os.path.expanduser("~")


class ReadPolicy(unittest.TestCase):
    def ok(self, *argv):
        self.assertIsNone(policy.check_read(list(argv)), argv)

    def no(self, *argv):
        self.assertIsNotNone(policy.check_read(list(argv)), argv)

    def test_allowed(self):
        self.ok("df", "-h")
        self.ok("du", "-xh", "--max-depth=1", "/home")
        self.ok("systemctl", "--user", "status", "pipewire")
        self.ok("systemctl", "list-units", "--failed")
        self.ok("journalctl", "-b", "-p", "err", "-n", "50")
        self.ok("systemd-analyze", "blame")
        self.ok("pacman", "-Qi", "linux")
        self.ok("pacman", "-Ss", "firefox")
        self.ok("ip", "addr", "show")
        self.ok("docker", "ps", "-a")
        self.ok("docker", "stats", "--no-stream")
        self.ok("find", "/var/log", "-name", "*.log", "-size", "+10M")
        self.ok("grep", "token", "/var/log/pacman.log")  # 패턴 문자열은 경로가 아님

    def test_denied_writes(self):
        self.no("rm", "-rf", "/tmp/x")
        self.no("systemctl", "restart", "sshd")
        self.no("systemctl", "--user", "stop", "pipewire")
        self.no("journalctl", "--vacuum-size=100M")
        self.no("journalctl", "-f")
        self.no("pacman", "-S", "firefox")
        self.no("pacman", "-Syu")
        self.no("pacman", "-Rns", "foo")
        self.no("ip", "link", "set", "eth0", "down")
        self.no("find", "/tmp", "-delete")
        self.no("find", "/", "-exec", "rm", "{}", ";")
        self.no("docker", "rm", "x")
        self.no("sort", "-o", "/etc/passwd", "x")
        self.no("/usr/bin/rm", "x")
        self.no("bash", "-c", "ls")
        self.no("env")

    def test_private_paths(self):
        self.no("cat", f"{H}/.ssh/id_ed25519")
        self.no("ls", "~/.ssh")
        self.no("cat", "/srv/app/.env")
        self.no("grep", "-r", "password", H)  # 홈 전체 재귀는 금지 경로를 훑음
        self.no("rg", "foo", "/")
        self.no("cat", "/etc/shadow")

    def test_rea(self):
        prov = config.load()["catalog"]["rea_provider"]
        self.ok("rea", "search", "/usr/bin/ls", "--pattern=^usage:", "--mode", "regex", "--provider", prov, "--format", "json")
        self.no("rea", "update")
        self.no("rea", "mcp")
        self.no("rea", "search", "/usr/bin/ls", "--provider", prov, "--http")
        self.no("rea", "search", "/usr/bin/ls", "--provider", "other")
        self.no("rea", "search", "/usr/bin/ls")  # 공급자를 안 정하면 거부
        self.no("rea", "search", "https://example.com", "--provider", prov)
        self.no("rea", "search", H + "/.ssh", "--provider", prov)
        self.no("rea", "search", H, "--provider", prov)  # 개인 폴더를 품은 상위 폴더 재귀 금지

    def test_classify(self):
        self.assertEqual(policy.classify_change(["rm", "-rf", "x"]), "destructive")
        self.assertEqual(policy.classify_change(["sudo", "rm", "x"]), "destructive")
        self.assertEqual(policy.classify_change(["sudo", "pacman", "-S", "x"]), "privileged")
        self.assertEqual(policy.classify_change(["pacman", "-Rns", "x"]), "destructive")
        self.assertEqual(policy.classify_change(["systemctl", "--user", "restart", "x"]), "change")


if __name__ == "__main__":
    unittest.main()
