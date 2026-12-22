from bs4 import BeautifulSoup
import json
from pathlib import Path
from subprocess import run
from shutil import copytree, rmtree, which
import sys
import pytest


path_tests = Path(__file__).parent.resolve()
# path_base = path_tests.joinpath("sites", "base")


# @pytest.fixture(scope="session")
# def sphinx_build(tmpdir_factory):
#     class SphinxBuild:
#         path_tmp = Path(tmpdir_factory.mktemp("build"))
#         path_book = path_tmp.joinpath("book")
#         path_build = path_book.joinpath("_build")
#         path_html = path_build.joinpath("html")
#         cmd_base =

#         def copy(self, path=None):
#             """Copy the specified book to our tests folder for building."""
#             if path is None:
#                 path = path_base
#             if not self.path_book.exists():
#                 copytree(path, self.path_book)

#         def build(self, cmd=None):
#             """Build the test book"""
#             cmd = [] if cmd is None else cmd
#             run(self.cmd_base + cmd, cwd=self.path_book, check=True)

#         def path(self, *args):
#             return self.path_html.joinpath(*args)

#         def get(self, *args):
#             path_page = self.path(*args)
#             if not path_page.exists():
#                 raise ValueError(f"{path_page} does not exist")
#             return BeautifulSoup(path_page.read_text(), "html.parser")

#         def clean(self):
#             """Clean the _build folder so files don't clash with new tests."""
#             rmtree(self.path_build)

#     return SphinxBuild()

#     def test_build


@pytest.fixture(scope="session")
def built_docs(tmpdir_factory):
    """Build the documentation once for all comment extension tests."""
    path_docs = path_tests.joinpath("..", "doc")
    path_config = path_tests.joinpath("config")
    path_tmp = Path(tmpdir_factory.mktemp("build"))
    path_build = path_tmp.joinpath("_build", "html")

    cmd = [
        sys.executable,
        "-m",
        "sphinx",
        str(path_docs),
        str(path_build),
        "-a",
        "-W",
        "-c",
        str(path_config),
    ]
    run(cmd, check=True)
    return path_build


def test_comments(file_regression, built_docs):
    # Load the index file to check if libraries are loaded properly
    soup = BeautifulSoup(built_docs.joinpath("index.html").read_text(), "html.parser")

    hypothesis = soup.find("script", attrs={"kind": "hypothesis"})
    file_regression.check(
        hypothesis.prettify(), basename="hypothesis", extension=".html"
    )

    dokieli = soup.find("script", attrs={"kind": "dokieli"})
    file_regression.check(dokieli.prettify(), basename="dokieli", extension=".html")

    utterances = soup.find("script", attrs={"kind": "utterances"})
    file_regression.check(
        utterances.prettify(), basename="utterances", extension=".html"
    )


def _run_node(script):
    """Execute JavaScript via Node stdin to avoid Windows command-line limits."""
    return run(
        ["node", "-"],
        input=script,
        encoding="utf-8",
        capture_output=True,
        text=True,
        check=True,
    )


def _run_utterances_js(html_text, utterances_js):
    """Execute the generated utterances script in Node using BeautifulSoup.select."""
    probe = f"""
const selectors = [];
const document = {{
    readyState: "complete",
    createElement: () => ({{ setAttribute() {{}} }}),
    querySelectorAll(sel) {{ selectors.push(sel); return []; }},
}};
try {{
{utterances_js}
}} catch (err) {{}}
console.log(JSON.stringify(selectors));
"""
    queried = json.loads(_run_node(probe).stdout)
    soup = BeautifulSoup(html_text, "html.parser")
    matches = {
        sel: [{"tag": el.name, "id": el.get("id")} for el in soup.select(sel)]
        for sel in dict.fromkeys(queried)
    }

    driver = f"""
const matches = {json.dumps(matches)};
const appended = [];
const document = {{
    readyState: "complete",
    createElement(tag) {{
        return {{
            tagName: tag.toUpperCase(),
            attrs: {{}},
            setAttribute(k, v) {{ this.attrs[k] = v; }},
        }};
    }},
    querySelectorAll(sel) {{
        return (matches[sel] || []).map((target) => ({{
            ...target,
            appendChild(script) {{ appended.push({{ target, script }}); }},
        }}));
    }},
}};
{utterances_js}
console.log(JSON.stringify(appended));
"""
    return json.loads(_run_node(driver).stdout)


def test_utterances_injection(built_docs):
    """Utterances injects into <section>, div.section, and safely skips empty pages."""
    if which("node") is None:
        pytest.skip("Node.js is required to execute utterances JS")

    index_html = built_docs.joinpath("index.html").read_text(encoding="utf8")
    soup = BeautifulSoup(index_html, "html.parser")
    utterances_js = soup.find("script", attrs={"kind": "utterances"}).string

    # Modern Sphinx / Jupyter Book uses <section> elements
    html5_appended = _run_utterances_js(index_html, utterances_js)
    assert len(html5_appended) == 1
    assert html5_appended[0]["target"]["tag"] == "section"
    assert html5_appended[0]["target"]["id"] == "configuration"
    assert html5_appended[0]["script"]["src"] == "https://utteranc.es/client.js"
    assert (
        html5_appended[0]["script"]["attrs"]["repo"]
        == "executablebooks/sphinx-comments"
    )

    # Legacy Sphinx HTML4 uses <div class="section"> elements
    legacy_html = (
        '<html><body><div class="section" id="top">'
        '<div class="section" id="last"></div></div></body></html>'
    )
    legacy_appended = _run_utterances_js(legacy_html, utterances_js)
    assert len(legacy_appended) == 1
    assert legacy_appended[0]["target"]["tag"] == "div"
    assert legacy_appended[0]["target"]["id"] == "last"

    # Pages without sections (including large pages) must not raise a TypeError
    large_empty_html = "<html><body>" + ("<p>x</p>" * 1500) + "</body></html>"
    empty_appended = _run_utterances_js(large_empty_html, utterances_js)
    assert empty_appended == []
