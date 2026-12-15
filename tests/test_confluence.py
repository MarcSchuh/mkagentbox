"""The allowlist of read/search tools against Atlassian's published tool names
(support.atlassian.com/atlassian-ai-gateway/docs/supported-tools/)."""

from fnmatch import fnmatchcase
from pathlib import Path

import pytest

from mkagentbox import confluence

READ = ["atlassianUserInfo", "getAccessibleAtlassianResources", "getConfluenceContent", "listConfluenceContent", "listConfluenceSpaces", "getConfluenceSpace", "getConfluenceComment", "listConfluenceContentVersions", "diffConfluenceContentVersions", "downloadConfluenceAttachment", "resolveConfluenceContentMacros", "searchConfluence", "getJiraIssue", "listJiraProjects", "listJiraIssueComments", "listJiraIssueTransitions", "lookupJiraAccountId", "getJiraCurrentUser", "listJiraBoards", "getJiraBoardSprintData", "downloadJiraIssueAttachment", "searchJiraIssuesUsingJql"]

WRITE = ["executeRead", "executeWrite", "executeDestructive", "discover", "search", "createConfluenceContent", "updateConfluenceContent", "createConfluenceSpace", "setConfluenceSpaceInstructions", "copyConfluenceContent", "moveConfluenceContent", "archiveConfluenceContent", "unarchiveConfluenceContent", "restoreConfluenceContentVersion", "convertConfluenceContentMode", "createJiraIssue", "editJiraIssue", "transitionJiraIssue", "addOrEditJiraIssueComment", "addOrEditJiraIssueWorklog", "createJiraIssueLink", "manageJiraProjectVersion", "manageJiraSprint", "createJiraBoard", "watchJiraIssue", "uploadAttachmentToJiraIssue", "editJiraEntityProperty", "createJiraIssueRemoteIssueLink", "convertJiraIssueHierarchy", "deleteJiraIssue", "deleteJiraComment", "deleteJiraIssueAttachment", "createJiraProject", "updateJiraProject", "updateJiraScreen"]


def allowed(tool: str) -> bool:
    return any(fnmatchcase(tool, p) for p in confluence.READ_TOOLS)


@pytest.mark.parametrize("tool", READ)
def test_read_tools_allowed(tool):
    assert allowed(tool)


@pytest.mark.parametrize("tool", WRITE)
def test_write_and_generic_tools_blocked(tool):
    assert not allowed(tool)


def test_prompt_steers_to_tools_not_web_login():
    hint = confluence.prompt_hint("https://x.atlassian.net", "start-hermes-agent-copilot.sh")
    assert "getJiraIssue" in hint and "web pages need a browser login" in hint
    assert "Only if an atlassian tool itself fails" in hint


def test_atlassian_access_is_not_called_read_only():
    """Only the write tools are hidden; the login itself can write.
    The agent is still told to only read, without a claim of a lock."""
    hint = confluence.prompt_hint("https://x.atlassian.net", "start-hermes-copilot.sh")
    assert "read-only" not in hint and "Only read and search there" in hint
    src = Path(confluence.__file__).parent
    for path in ("cli.py", "confluence.py", "agents/base.py", "templates/opencode/confluence-login.sh"):
        assert "read-only" not in (src / path).read_text().lower(), path
