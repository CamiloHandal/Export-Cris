import base64
import json
import mimetypes
import re
import shutil
import socket
import sys
import threading
import uuid
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import unquote, urlparse

from ordo_importer import (
    _extract_abilities,
    _extract_attacks,
    _extract_attributes,
    _extract_inventory,
    _extract_rituals,
    _extract_skills,
    _find_portrait_near,
    _to_int,
    find_cris_json_files,
)

DEFAULT_SKILLS = [
    ("Acrobacia+", "AGI"),
    ("Adestramento*", "PRE"),
    ("Artes*", "PRE"),
    ("Atletismo", "FOR"),
    ("Atualidades", "INT"),
    ("Ciências*", "INT"),
    ("Crime*+", "AGI"),
    ("Diplomacia", "PRE"),
    ("Enganação", "PRE"),
    ("Fortitude", "VIG"),
    ("Furtividade+", "AGI"),
    ("Iniciativa", "AGI"),
    ("Intimidação", "PRE"),
    ("Intuição", "PRE"),
    ("Investigação", "INT"),
    ("Luta", "FOR"),
    ("Medicina", "INT"),
    ("Ocultismo*", "INT"),
    ("Percepção", "PRE"),
    ("Pilotagem*", "AGI"),
    ("Pontaria", "AGI"),
    ("Profissão*", "INT"),
    ("Reflexos", "AGI"),
    ("Religião*", "PRE"),
    ("Sobrevivência", "INT"),
    ("Tática*", "INT"),
    ("Tecnologia*", "INT"),
    ("Vontade", "PRE"),
]


def _get_ui_dir() -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS) / "offline_ui"
    return Path(__file__).resolve().parent / "offline_ui"


def _make_blank_agent(name: str = "Novo Agente") -> Dict[str, Any]:
    now = datetime.now().strftime("%d/%m/%Y")
    return {
        "id": uuid.uuid4().hex[:20],
        "created_at": f"Registrado em {now}",
        "updated_at": datetime.now().isoformat(),
        "portrait": "",
        "header": {
            "personagem": name,
            "jogador": "",
            "origem": "",
            "classe": "Combatente",
            "trilha": "",
        },
        "mode": {
            "use_pd": False,
            "use_nivel": False,
        },
        "attributes": {"AGI": 1, "FOR": 1, "INT": 1, "PRE": 1, "VIG": 1},
        "vitals": {
            "nivel": 1,
            "nex": 5,
            "pe_turno": 1,
            "deslocamento": "9m / 6q",
            "pv_atual": 20,
            "pv_max": 20,
            "pe_atual": 2,
            "pe_max": 2,
            "san_atual": 12,
            "san_max": 12,
            "pd_atual": 14,
            "pd_max": 14,
            "def_equip": 0,
            "def_outros": 0,
            "bloqueio": 0,
            "esquiva": 0,
            "protecao": "",
            "resistencias": "",
            "proficiencias": "Armas simples",
        },
        "skills": [
            {"name": sk_name, "attr": attr, "training": 0, "other": 0}
            for sk_name, attr in DEFAULT_SKILLS
        ],
        "combat": [],
        "abilities": [],
        "rituals": [],
        "inventory": [],
        "description": {
            "anotacoes": "",
            "aparencia": "",
            "personalidade": "",
            "historico": "",
            "objetivo": "",
        },
    }


def _cris_json_to_offline_agent(cris_data: Dict[str, Any], portrait_filename: str = "") -> Dict[str, Any]:
    header = cris_data.get("header", {})
    stats = cris_data.get("stats", {})
    tabs = cris_data.get("tabs", {})
    raw_stats = str(stats.get("raw_text", ""))

    agent = _make_blank_agent(header.get("personagem") or cris_data.get("card_name") or "Agente")
    agent["_attrsFixed"] = True
    agent["id"] = cris_data.get("id") or agent["id"]
    agent["created_at"] = cris_data.get("card_register_date") or agent["created_at"]
    agent["portrait"] = portrait_filename
    agent["header"] = {
        "personagem": header.get("personagem") or cris_data.get("card_name") or "Agente",
        "jogador": header.get("jogador") or "",
        "origem": header.get("origem") or "",
        "classe": header.get("classe") or cris_data.get("card_class") or "",
        "trilha": "",
    }

    attrs = _extract_attributes(stats)
    agent["attributes"] = {
        "AGI": attrs[0],
        "FOR": attrs[1],
        "INT": attrs[2],
        "PRE": attrs[3],
        "VIG": attrs[4],
    }

    has_nivel = "NÍVEL" in raw_stats.upper()
    has_pd = ("DETERMINAÇÃO" in raw_stats.upper()) or ("PD / TURNO" in raw_stats.upper())
    agent["mode"] = {"use_pd": has_pd, "use_nivel": has_nivel}

    vitals_list = stats.get("vitals", [])
    status_nums: List[int] = []
    nex = 5
    nivel = 1
    pe_turno = 1
    def_eq = 0
    def_ou = 0
    protecao = ""
    resistencias = ""
    desl_parts: List[str] = []

    for v in vitals_list:
        lbl = str(v.get("label", "")).strip().upper()
        val = str(v.get("value", "")).strip()
        if "NEX" in lbl:
            nex = _to_int(val, 5)
        elif "TURNO" in lbl:
            pe_turno = _to_int(val, 1)
        elif "EQUIP" in lbl:
            def_eq = _to_int(val, 0)
        elif "OUTROS" in lbl:
            def_ou = _to_int(val, 0)
        elif "PROTE" in lbl:
            protecao = val
        elif "RESIST" in lbl:
            resistencias = val
        elif lbl == "M /" and val:
            desl_parts.append(val)
        elif lbl == "STATUS" and val:
            status_nums.append(_to_int(val, 0))

    if has_nivel:
        m_niv = re.search(r"NÍVEL\s*\n\s*(\d+)", raw_stats, re.I)
        if m_niv:
            nivel = int(m_niv.group(1))

    proficiencias = ""
    for m in stats.get("misc", []):
        if "PROFICI" in str(m.get("label", "")).upper():
            proficiencias = str(m.get("value", ""))

    pv_a = status_nums[0] if len(status_nums) >= 1 else 20
    pv_m = status_nums[1] if len(status_nums) >= 2 and status_nums[1] > 0 else pv_a
    pd_a = status_nums[2] if len(status_nums) >= 3 else 12
    pd_m = status_nums[3] if len(status_nums) >= 4 and status_nums[3] >= pd_a and status_nums[3] > 0 else pd_a
    desl_str = f"{desl_parts[0]}m / {desl_parts[1]}q" if len(desl_parts) >= 2 else "9m / 6q"

    agent["vitals"].update(
        {
            "nivel": nivel,
            "nex": nex,
            "pe_turno": pe_turno,
            "deslocamento": desl_str,
            "pv_atual": pv_a,
            "pv_max": pv_m,
            "pe_atual": pd_a,
            "pe_max": pd_m,
            "san_atual": pd_a,
            "san_max": pd_m,
            "pd_atual": pd_a,
            "pd_max": pd_m,
            "def_equip": def_eq,
            "def_outros": def_ou,
            "protecao": protecao,
            "resistencias": resistencias,
            "proficiencias": proficiencias,
        }
    )

    # Skills
    parsed_skills = _extract_skills(cris_data.get("skills", []))
    skills_out = []
    for sk_name, default_attr in DEFAULT_SKILLS:
        base_key = re.sub(r"[*+]", "", sk_name).strip()
        sk_data = parsed_skills.get(base_key, {"g": "0", "b": "0"})
        skills_out.append(
            {
                "name": sk_name,
                "attr": default_attr,
                "training": _to_int(sk_data.get("g", 0), 0),
                "other": _to_int(sk_data.get("b", 0), 0),
            }
        )
    agent["skills"] = skills_out

    # Combat (preserve full text description right on the attack!)
    combat_tab = tabs.get("COMBATE") or {}
    attacks, _ = _extract_attacks(combat_tab)
    raw_combat_cards = combat_tab.get("cards", [])
    combat_out = []
    for idx, atk in enumerate(attacks):
        raw_body = raw_combat_cards[idx].get("body", "") if idx < len(raw_combat_cards) else ""
        # Keep non-metadata description lines
        extra_lines = []
        for line in raw_body.splitlines():
            s = line.strip()
            if not s:
                continue
            if re.match(
                r"^(Dano|Cr[íi]tico|Ataque B[ôo]nus|Tipo de Dano|Dano Extra|Alcance|Per[íi]cia|Atributo Dano|Remover|Editar)\s*:?",
                s,
                re.I,
            ):
                continue
            if re.fullmatch(r"\d+(\s+\d+)?", s):
                continue
            extra_lines.append(s)

        m_tipo = re.search(r"^Tipo de Dano:\s*(.*)$", raw_body, re.I | re.M)
        m_dano_raw = re.search(r"^Dano:\s*(.*)$", raw_body, re.I | re.M)
        combat_out.append(
            {
                "name": atk.get("n", "Ataque"),
                "damage": m_dano_raw.group(1).strip() if m_dano_raw else atk.get("d", ""),
                "crit": f"{atk.get('margem', 20)}/{atk.get('mult', 'x2')}",
                "bonus": atk.get("customAtkBonus", 0),
                "damage_type": m_tipo.group(1).strip() if m_tipo else "",
                "range": atk.get("c", ""),
                "skill": atk.get("skill", "Luta") or "Luta",
                "notes": "\n\n".join(extra_lines),
            }
        )
    agent["combat"] = combat_out

    # Abilities
    habs = _extract_abilities(tabs.get("HABILIDADES") or {})
    agent["abilities"] = [{"name": h["n"], "description": h["d"]} for h in habs]

    # Rituals
    rits = _extract_rituals(tabs.get("RITUAIS") or {})
    agent["rituals"] = [
        {
            "name": r["n"],
            "element": r["el"],
            "circle": r["c"],
            "cost": r["pe"],
            "description": r["d"],
        }
        for r in rits
    ]

    # Inventory
    invs = _extract_inventory(tabs.get("INVENTÁRIO") or tabs.get("INVENTARIO") or {})
    agent["inventory"] = [
        {
            "name": it["n"],
            "category": it["cat"],
            "spaces": it["esp"],
            "description": it["d"],
        }
        for it in invs
    ]

    # Description
    desc_tab = tabs.get("DESCRIÇÃO") or tabs.get("DESCRICAO") or {}
    for f in desc_tab.get("fields", []):
        fl = str(f.get("label", "")).strip().lower()
        fv = str(f.get("value", "")).strip()
        if "anota" in fl:
            agent["description"]["anotacoes"] = fv
        elif "apar" in fl:
            agent["description"]["aparencia"] = fv
        elif "personalidade" in fl:
            agent["description"]["personalidade"] = fv
        elif "hist" in fl:
            agent["description"]["historico"] = fv
        elif "objetivo" in fl:
            agent["description"]["objetivo"] = fv

    return agent


class OfflineCrisStore:
    def __init__(self, backup_root: Path) -> None:
        self.backup_root = backup_root
        self.db_root = backup_root / "_cris_offline"
        self.agents_dir = self.db_root / "agents"
        self.portraits_dir = self.db_root / "portraits"
        self.agents_dir.mkdir(parents=True, exist_ok=True)
        self.portraits_dir.mkdir(parents=True, exist_ok=True)

        # Auto-import existing Backup_CRIS sheets on first launch if library is empty
        if not list(self.agents_dir.glob("*.json")):
            self.import_from_backup(backup_root)

    def import_from_backup(self, folder: Path) -> int:
        count = 0
        for json_path in find_cris_json_files(folder):
            if "_cris_offline" in json_path.parts:
                continue
            try:
                cris_data = json.loads(json_path.read_text(encoding="utf-8"))
                agent_id = cris_data.get("id") or uuid.uuid4().hex[:20]
                dest_json = self.agents_dir / f"{agent_id}.json"
                if dest_json.exists():
                    continue

                portrait_filename = ""
                p_src = _find_portrait_near(json_path)
                if p_src and p_src.exists():
                    portrait_filename = f"{agent_id}{p_src.suffix.lower()}"
                    shutil.copy2(p_src, self.portraits_dir / portrait_filename)

                agent = _cris_json_to_offline_agent(cris_data, portrait_filename=portrait_filename)
                agent["id"] = agent_id
                dest_json.write_text(json.dumps(agent, ensure_ascii=False, indent=2), encoding="utf-8")
                count += 1
            except Exception:
                continue
        return count

    def list_agents(self) -> List[Dict[str, Any]]:
        items: List[Dict[str, Any]] = []
        for p in sorted(self.agents_dir.glob("*.json")):
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                items.append(
                    {
                        "id": data.get("id", p.stem),
                        "name": data.get("header", {}).get("personagem", "Agente"),
                        "classe": data.get("header", {}).get("classe", ""),
                        "origem": data.get("header", {}).get("origem", ""),
                        "created_at": data.get("created_at", ""),
                        "portrait": data.get("portrait", ""),
                    }
                )
            except Exception:
                continue
        items.sort(key=lambda x: x["name"].lower())
        return items

    def get_agent(self, agent_id: str) -> Optional[Dict[str, Any]]:
        p = self.agents_dir / f"{agent_id}.json"
        if not p.exists():
            return None
        return json.loads(p.read_text(encoding="utf-8"))

    def create_agent(self, name: str = "Novo Agente", duplicate_from: Optional[str] = None) -> Dict[str, Any]:
        if duplicate_from:
            src = self.get_agent(duplicate_from)
            if src:
                agent = json.loads(json.dumps(src))
                new_id = uuid.uuid4().hex[:20]
                agent["id"] = new_id
                agent["header"]["personagem"] = f"{src['header'].get('personagem', 'Agente')} (Cópia)"
                if src.get("portrait"):
                    src_img = self.portraits_dir / src["portrait"]
                    if src_img.exists():
                        new_img_name = f"{new_id}{src_img.suffix}"
                        shutil.copy2(src_img, self.portraits_dir / new_img_name)
                        agent["portrait"] = new_img_name
                self.save_agent(new_id, agent)
                return agent

        agent = _make_blank_agent(name or "Novo Agente")
        self.save_agent(agent["id"], agent)
        return agent

    def save_agent(self, agent_id: str, data: Dict[str, Any]) -> Dict[str, Any]:
        data["id"] = agent_id
        data["updated_at"] = datetime.now().isoformat()
        p = self.agents_dir / f"{agent_id}.json"
        p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        return data

    def delete_agent(self, agent_id: str) -> bool:
        p = self.agents_dir / f"{agent_id}.json"
        if p.exists():
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                if data.get("portrait"):
                    img = self.portraits_dir / data["portrait"]
                    if img.exists():
                        img.unlink()
            except Exception:
                pass
            p.unlink()
            return True
        return False

    def save_portrait_data_uri(self, agent_id: str, data_uri: str) -> str:
        m = re.match(r"^data:image/([a-zA-Z0-9+.-]+);base64,(.+)$", data_uri, re.S)
        if not m:
            raise ValueError("Formato de imagem inválido")
        ext = m.group(1).lower().replace("jpeg", "jpg")
        raw = base64.b64decode(m.group(2))
        filename = f"{agent_id}.{ext}"
        (self.portraits_dir / filename).write_bytes(raw)
        agent = self.get_agent(agent_id)
        if agent:
            agent["portrait"] = filename
            self.save_agent(agent_id, agent)
        return filename


class OfflineCrisServer:
    def __init__(self, backup_root: Path, port: int = 8765) -> None:
        self.store = OfflineCrisStore(backup_root)
        self.ui_dir = _get_ui_dir()
        self.port = self._find_free_port(port)
        self.httpd: Optional[ThreadingHTTPServer] = None
        self.thread: Optional[threading.Thread] = None

    @staticmethod
    def _find_free_port(preferred: int) -> int:
        for port in range(preferred, preferred + 20):
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                try:
                    s.bind(("127.0.0.1", port))
                    return port
                except OSError:
                    continue
        return 0

    def start(self) -> str:
        if self.httpd is not None:
            return f"http://127.0.0.1:{self.port}/"

        store = self.store
        ui_dir = self.ui_dir

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                return

            def _send_json(self, obj: Any, status: int = 200) -> None:
                body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _send_file(self, path: Path) -> None:
                if not path.exists() or not path.is_file():
                    self.send_error(HTTPStatus.NOT_FOUND)
                    return
                ctype, _ = mimetypes.guess_type(str(path))
                body = path.read_bytes()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", ctype or "application/octet-stream")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _read_json(self) -> Dict[str, Any]:
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length) if length > 0 else b"{}"
                return json.loads(raw.decode("utf-8"))

            def do_GET(self) -> None:
                parsed = urlparse(self.path)
                path = unquote(parsed.path)

                if path == "/api/agents":
                    self._send_json({"agents": store.list_agents(), "root": str(store.backup_root)})
                    return

                if path.startswith("/api/agents/"):
                    agent_id = path.split("/api/agents/", 1)[1].strip("/")
                    agent = store.get_agent(agent_id)
                    if agent is None:
                        self._send_json({"error": "Agente não encontrado"}, status=404)
                    else:
                        self._send_json(agent)
                    return

                if path.startswith("/api/portraits/"):
                    fname = Path(path.split("/api/portraits/", 1)[1]).name
                    self._send_file(store.portraits_dir / fname)
                    return

                # Static UI files
                rel = path.lstrip("/") or "index.html"
                candidate = ui_dir / rel
                if candidate.exists() and candidate.is_file():
                    self._send_file(candidate)
                else:
                    self._send_file(ui_dir / "index.html")

            def do_POST(self) -> None:
                parsed = urlparse(self.path)
                path = unquote(parsed.path)

                if path == "/api/agents":
                    payload = self._read_json()
                    agent = store.create_agent(
                        name=payload.get("name", "Novo Agente"),
                        duplicate_from=payload.get("duplicate_from"),
                    )
                    self._send_json(agent, status=201)
                    return

                if path == "/api/import-backup":
                    added = store.import_from_backup(store.backup_root)
                    self._send_json({"imported": added, "agents": store.list_agents()})
                    return

                if path.startswith("/api/agents/") and path.endswith("/portrait"):
                    agent_id = path.split("/api/agents/", 1)[1].rsplit("/portrait", 1)[0].strip("/")
                    payload = self._read_json()
                    try:
                        fname = store.save_portrait_data_uri(agent_id, payload.get("data_uri", ""))
                        self._send_json({"portrait": fname})
                    except Exception as e:
                        self._send_json({"error": str(e)}, status=400)
                    return

                self.send_error(HTTPStatus.NOT_FOUND)

            def do_PUT(self) -> None:
                parsed = urlparse(self.path)
                path = unquote(parsed.path)
                if path.startswith("/api/agents/"):
                    agent_id = path.split("/api/agents/", 1)[1].strip("/")
                    payload = self._read_json()
                    saved = store.save_agent(agent_id, payload)
                    self._send_json(saved)
                    return
                self.send_error(HTTPStatus.NOT_FOUND)

            def do_DELETE(self) -> None:
                parsed = urlparse(self.path)
                path = unquote(parsed.path)
                if path.startswith("/api/agents/"):
                    agent_id = path.split("/api/agents/", 1)[1].strip("/")
                    ok = store.delete_agent(agent_id)
                    self._send_json({"deleted": ok})
                    return
                self.send_error(HTTPStatus.NOT_FOUND)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", self.port), Handler)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        return f"http://127.0.0.1:{self.port}/"

    def stop(self) -> None:
        if self.httpd:
            self.httpd.shutdown()
            self.httpd.server_close()
            self.httpd = None


if __name__ == "__main__":
    import webbrowser

    root = Path.home() / "Documents" / "Backup_CRIS"
    srv = OfflineCrisServer(root)
    url = srv.start()
    print(f"C.R.I.S. Offline rodando em {url} (Ctrl+C para encerrar)")
    webbrowser.open(url)
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        srv.stop()
