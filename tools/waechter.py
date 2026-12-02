"""Wächter: prüft, ob das Archiv noch läuft, und öffnet sonst ein GitHub-Issue (GitHub schickt dir dazu eine E-Mail).

Geprüft wird:
  - Hugging-Face-Dataset: letzter Commit mit Messungen (cml/…) jünger als GRENZE_MIN
  - Branch „archiv“: stationen/live.json jünger als GRENZE_MIN (Live-Werte der App)
Läuft wieder alles, wird das offene Issue mit einem Kommentar geschlossen.
Umgebung: HF_TOKEN, HF_REPO, GH_TOKEN (Actions: github.token), GITHUB_REPOSITORY
"""
import json, os, sys, urllib.request
from datetime import datetime, timezone

GRENZE_MIN = 60
TITEL = "Archiv steht: keine neuen Messungen"


def gh(method, path, body=None):
    req = urllib.request.Request(f"https://api.github.com/repos/{os.environ['GITHUB_REPOSITORY']}{path}", method=method,
                                 data=None if body is None else json.dumps(body).encode(),
                                 headers={"Authorization": f"Bearer {os.environ['GH_TOKEN']}", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read() or b"null")


def alter_hf():
    from huggingface_hub import HfApi
    api = HfApi(token=os.environ["HF_TOKEN"])
    for c in api.list_repo_commits(os.environ["HF_REPO"], repo_type="dataset"):
        if "Messungen" in c.title:
            return (datetime.now(timezone.utc) - c.created_at).total_seconds() / 60
    return 1e9


def alter_live():
    req = urllib.request.Request(f"https://api.github.com/repos/{os.environ['GITHUB_REPOSITORY']}/commits?sha=archiv&path=stationen/live.json&per_page=1",
                                 headers={"Authorization": f"Bearer {os.environ['GH_TOKEN']}"})
    with urllib.request.urlopen(req, timeout=30) as r:
        t = json.loads(r.read())[0]["commit"]["committer"]["date"]
    return (datetime.now(timezone.utc) - datetime.fromisoformat(t.replace("Z", "+00:00"))).total_seconds() / 60


def main():
    probleme = []
    for name, f in (("Stationsarchiv (Hugging Face)", alter_hf), ("Live-Werte der App (Branch archiv)", alter_live)):
        try:
            m = f()
            print(f"{name}: letzte Daten vor {m:.0f} min")
            if m > GRENZE_MIN:
                probleme.append(f"- **{name}**: letzte Daten vor {m / 60:.1f} h")
        except Exception as e:
            probleme.append(f"- **{name}**: Prüfung fehlgeschlagen ({str(e)[:120]})")
    offen = [i for i in gh("GET", "/issues?state=open&per_page=50") if i["title"] == TITEL]
    jetzt = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    if probleme:
        text = (f"Stand {jetzt}:\n\n" + "\n".join(probleme) +
                "\n\nPrüfen auf dem Pi: `bash ~/wind-como/tools/pi/status.sh` (Strom, WLAN, Dienst `wind-stationen`).")
        if offen:
            gh("POST", f"/issues/{offen[0]['number']}/comments", {"body": text})
        else:
            gh("POST", "/issues", {"title": TITEL, "body": text})
        print("Problem gemeldet")
        sys.exit(1)
    for i in offen:
        gh("POST", f"/issues/{i['number']}/comments", {"body": f"Läuft wieder ({jetzt})."})
        gh("PATCH", f"/issues/{i['number']}", {"state": "closed"})
    print("alles in Ordnung")


if __name__ == "__main__":
    main()
