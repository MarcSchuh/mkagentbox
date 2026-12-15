"""The read-only allowlist against Atlassian's published tool names
(support.atlassian.com/atlassian-ai-gateway/docs/supported-tools/)."""

from fnmatch import fnmatchcase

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
