"""public-retired.txt (2026-12-13): only files retired on purpose may leave the public mirror; each listed path must
really be gone from this tree, carry a date and a reason, and the publish script must filter before it refuses."""
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PUBLISH = ROOT / "scripts" / ("push" + "-public.sh")


def _entries():
    for line in (ROOT / "public-retired.txt").read_text().splitlines():
        if line.strip() and not line.lstrip().startswith("#"):
            yield line.split("|")


def test_each_retired_path_is_gone_dated_and_explained():
    rows = list(_entries())
    assert rows
    for parts in rows:
        assert len(parts) == 3, parts
        path, date, why = (p.strip() for p in parts)
        assert not (ROOT / path).exists(), f"{path} is listed as retired but still in the tree"
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", date) and len(why) > 20


def test_publish_filters_retired_paths_before_refusing():
    s = PUBLISH.read_text()
    assert s.index('retired_list="${repo_root}/public-retired.txt"') < s.index("REFUSED: publishing would delete public-only files")
    assert "grep -Fvx -f" in s                      # exact-path match only, never a pattern


def test_filter_keeps_unlisted_deletions(tmp_path):
    retired = tmp_path / "r.txt"
    retired.write_text("a/retired.conf|2026-12-11|removed on purpose for a stated reason\n")
    script = (
        'missing=$(printf "a/retired.conf\\nb/other.conf\\n");'
        f'retired=$(grep -vE "^[[:space:]]*(#|$)" {retired} | cut -d"|" -f1);'
        'printf "%s\\n" "$missing" | grep -Fvx -f <(printf "%s\\n" "$retired") || true'
    )
    out = subprocess.run(["bash", "-c", script], capture_output=True, text=True).stdout.split()
    assert out == ["b/other.conf"]
