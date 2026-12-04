"""Collect a version-specific reading corpus before selecting audiovisual excerpts."""
import json
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import urlopen


def collect(get, *, release=None, project=None):
    gaps = []

    def read(path, optional=False):
        code, body = get(path)
        if code == 404 and optional:
            gaps.append(path)
            return None
        if code != 200:
            raise ValueError(f"取原作失败 HTTP {code}：{path}。若版本已替换，请核对新版后重新读取。")
        return json.loads(body)

    def ident(value):
        return quote(str(value), safe="")

    routes = []
    if release is not None:
        prefix = f"/api/public/releases/{ident(release)}"
        snapshot = read(prefix + "/manifest")
        for route in snapshot["manifest"]["story_paths"]:
            chapters = []
            for chapter in route["chapters"]:
                cid = ident(chapter["path_chapter_id"])
                graph = read(f"{prefix}/path-chapters/{cid}/vn-graph", optional=True)
                chapters.append({"chapter": chapter, "graph": graph})
            routes.append({"id": route["id"], "chapters": chapters})
        return {"release": release, "version": snapshot["version"], "manifest": snapshot["manifest"],
                "routes": routes, "missing": gaps}

    project_path = f"/api/projects/{ident(project)}"
    meta = read(project_path)
    bible = read(project_path + "/bible", optional=True)
    for route in read(project_path + "/story-paths"):
        path = f"/api/story-paths/{ident(route['id'])}"
        outline = read(path + "/scene-outline", optional=True)
        scenes = {}
        for node in (outline or {}).get("nodes", []):
            nid = node["id"]
            scenes[nid] = read(f"{path}/scene-outline/nodes/{ident(nid)}/content", optional=True)
        chapters = []
        for chapter in read(path + "/chapters"):
            cid = ident(chapter["id"])
            script = read(f"/api/path-chapters/{cid}/script", optional=True)
            chapters.append({"chapter": chapter, "script": script})
        routes.append({"path": route, "outline": outline, "scenes": scenes, "chapters": chapters})
    return {"project": project, "basis": "当前创作稿", "metadata": meta, "bible": bible,
            "routes": routes, "missing": gaps}


def public_reader(base):
    def get(path):
        try:
            with urlopen(base.rstrip("/") + path, timeout=30) as response:
                return response.status, response.read()
        except HTTPError as error:
            return error.code, b""
    return get

