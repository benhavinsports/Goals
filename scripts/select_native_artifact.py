"""Retrieve the native artifact for the exact successful workflow_run attempt."""
import datetime
import hashlib
import io
import json
import os
import re
import subprocess
import zipfile
from pathlib import Path, PurePosixPath


def stamp(value):
    return datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))


def select_artifacts(attempt, artifacts, run_id, head_sha):
    """Select only artifacts created during this exact attempt, never a prior rerun."""
    lo, hi = map(stamp, (attempt["run_started_at"], attempt["updated_at"]))
    pattern = re.compile(r"nhl-blender-isolated-(\d{4}-\d{2}-\d{2})-" + str(run_id) + r"$")

    def belongs(artifact):
        run = artifact.get("workflow_run") or {}
        return (artifact.get("expired") is False
                and str(run.get("id")) == str(run_id)
                and run.get("head_sha") == head_sha
                and lo <= stamp(artifact["created_at"]) <= hi)

    scoped = [a for a in artifacts if belongs(a)]
    outputs = [a for a in scoped if pattern.fullmatch(a["name"])]
    if len(outputs) != 1:
        raise ValueError(f"Expected one native output for attempt; found {len(outputs)}")
    result = outputs[0]
    input_name = result["name"].replace("nhl-blender-isolated-", "nhl-blender-inputs-", 1)
    inputs = [a for a in scoped if a["name"] == input_name]
    if len(inputs) > 1:
        raise ValueError("Multiple matching inputs for one native attempt")
    return result, inputs[0] if inputs else None


def gh_json(endpoint):
    return json.loads(subprocess.check_output(["gh", "api", endpoint]))


def manifest(repo, run_id):
    rows = []
    page = 1
    while True:
        chunk = gh_json(f"repos/{repo}/actions/runs/{run_id}/artifacts?per_page=100&page={page}")["artifacts"]
        rows.extend(chunk)
        if len(chunk) < 100:
            return rows
        page += 1


def verify_archive(artifact, raw):
    digest = "sha256:" + hashlib.sha256(raw).hexdigest()
    if artifact.get("digest") != digest:
        raise ValueError(f"Output artifact digest mismatch for {artifact['id']}")
    return digest


def main():
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())["workflow_run"]
    repo = os.environ["GITHUB_REPOSITORY"]
    rid, attempt, head = event["id"], event["run_attempt"], event["head_sha"]
    endpoint = f"repos/{repo}/actions/runs/{rid}"

    # A queued completion from a superseded attempt must not publish stale output.
    if gh_json(endpoint)["run_attempt"] != attempt:
        print(f"Skipping superseded native attempt {rid}/{attempt}")
        return
    metadata = gh_json(f"{endpoint}/attempts/{attempt}")
    if (metadata["id"] != rid or metadata["run_attempt"] != attempt
            or metadata["head_sha"] != head or metadata["conclusion"] != "success"
            or metadata["status"] != "completed"):
        raise ValueError("Native completion does not match its successful attempt receipt")

    output, inputs = select_artifacts(metadata, manifest(repo, rid), rid, head)
    raw = subprocess.check_output(["gh", "api", f"repos/{repo}/actions/artifacts/{output['id']}/zip"])
    digest = verify_archive(output, raw)
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        members = archive.namelist()
        for name in members:
            path = PurePosixPath(name)
            if path.is_absolute() or ".." in path.parts or "\\" in name:
                raise ValueError(f"Unsafe native artifact member: {name}")
        result_paths = [n for n in members if n.endswith(".json")]
        if len(result_paths) == 1:
            result = json.loads(archive.read(result_paths[0]))
            if inputs is None and result.get("selection_status") != "no_games_scheduled":
                raise ValueError("Native output has no corresponding attempt-scoped input artifact")
            if result.get("date") != output["name"].split("isolated-", 1)[1][:10]:
                raise ValueError("Native output date does not match artifact")
        elif result_paths:
            raise ValueError("More than one native result JSON in exact artifact")

        # Recheck after download, in case a retry started while this run was queued.
        if gh_json(endpoint)["run_attempt"] != attempt:
            print(f"Skipping superseded native attempt {rid}/{attempt} after download")
            return

        archive.extractall("native-result")

    receipt = {
        "run_id": rid,
        "run_attempt": attempt,
        "head_sha": head,
        "artifact_id": output["id"],
        "artifact_digest": digest,
        "artifact_created_at": output["created_at"],
        "input_artifact_id": inputs["id"] if inputs else None,
        "input_artifact_digest": inputs.get("digest") if inputs else None,
        "input_artifact_created_at": inputs["created_at"] if inputs else None,
    }
    print("Native attempt artifact receipt:", json.dumps(receipt, sort_keys=True))
    with open(os.environ["GITHUB_OUTPUT"], "a") as stream:
        print("name=" + output["name"], file=stream)
        print("receipt=" + json.dumps(receipt, separators=(",", ":")), file=stream)


if __name__ == "__main__":
    main()
