import base64
import html
import json
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional


def sanitize_filename(name: str, fallback: str = "Agente") -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", (name or "").strip())
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    return cleaned[:80] if cleaned else fallback


def _esc(val: Any) -> str:
    if val is None:
        return ""
    return html.escape(str(val))


def _nl2br(val: Any) -> str:
    return _esc(val).replace("\n", "<br>")


def _clean_card_body(val: Any) -> str:
    if not val:
        return ""
    ui_words = {
        "remover",
        "editar",
        "excluir",
        "duplicar",
        "ver mais",
        "ver menos",
        "fechar",
        "cancelar",
        "salvar",
    }
    lines = [line.strip() for line in str(val).splitlines()]
    kept = [line for line in lines if line.lower() not in ui_words]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).strip()


def build_sheet_html(sheet: Dict[str, Any], portrait_data_uri: str = "") -> str:
    header = sheet.get("header", {})
    name = header.get("personagem") or sheet.get("card_name") or "Agente Sem Nome"
    jogador = header.get("jogador", "")
    origem = header.get("origem", "")
    classe = header.get("classe") or sheet.get("card_class", "")
    agent_id = sheet.get("id", "")
    url = sheet.get("url", "")
    exported_at = sheet.get("exported_at", datetime.now().strftime("%d/%m/%Y %H:%M"))

    stats = sheet.get("stats", {})
    attributes = stats.get("attributes", [])
    vitals = stats.get("vitals", [])
    misc_stats = stats.get("misc", [])
    raw_stats_text = stats.get("raw_text", "")

    skills = sheet.get("skills", [])
    tabs = sheet.get("tabs", {})

    portrait_html = (
        f'<img class="portrait" src="{portrait_data_uri}" alt="{_esc(name)}">'
        if portrait_data_uri
        else '<div class="portrait placeholder">Sem Foto</div>'
    )

    # Attributes grid
    attr_html = ""
    if attributes:
        cards = "".join(
            f'<div class="attr-box"><div class="attr-label">{_esc(a.get("label", ""))}</div>'
            f'<div class="attr-value">{_esc(a.get("value", ""))}</div></div>'
            for a in attributes
        )
        attr_html = f'<div class="attr-grid">{cards}</div>'

    # Vitals / status grid
    vitals_html = ""
    if vitals:
        items = "".join(
            f'<div class="stat-pill"><span class="stat-k">{_esc(v.get("label", ""))}</span>'
            f'<span class="stat-v">{_esc(v.get("value", ""))}</span></div>'
            for v in vitals
        )
        vitals_html = f'<div class="stats-grid">{items}</div>'

    # Misc stats (Defesa, Proteção, Resistências, Proficiências, etc.)
    misc_html = ""
    if misc_stats:
        rows = "".join(
            f'<div class="misc-item"><strong>{_esc(m.get("label", ""))}:</strong> {_nl2br(m.get("value", ""))}</div>'
            for m in misc_stats
            if m.get("value") or m.get("label")
        )
        misc_html = f'<div class="misc-box">{rows}</div>'

    if not attr_html and not vitals_html and not misc_html and raw_stats_text:
        misc_html = f'<pre class="raw-block">{_esc(raw_stats_text)}</pre>'

    # Skills table (2-column compact layout with clean badges)
    skills_html = ""
    if skills:
        def _render_skill_rows(chunk: List[Dict[str, Any]]) -> str:
            rows_out = []
            for row in chunk:
                cells = row.get("cells", [])
                s_name = row.get("name") or (cells[0] if len(cells) > 0 else "")
                s_attr = row.get("attribute") or (cells[1] if len(cells) > 1 else "")
                s_bonus = row.get("bonus") or (cells[2] if len(cells) > 2 else "0")
                s_train = row.get("training") or (cells[3] if len(cells) > 3 else "")
                s_other = row.get("other") or (cells[4] if len(cells) > 4 else "0")

                is_trained = (s_bonus not in ("", "0", "+0")) or (
                    s_train not in ("", "0", "Destreinado")
                )
                row_cls = ' class="skill-trained"' if is_trained else ""
                other_disp = "" if s_other in ("", "0", "+0") else s_other
                train_short = (
                    s_train.replace("Destreinado", "—")
                    .replace("Treinado (+5)", "Treinado")
                    .replace("Veterano (+10)", "Veterano")
                    .replace("Expert (+15)", "Expert")
                )
                rows_out.append(
                    f"<tr{row_cls}>"
                    f'<td class="sk-name">{_esc(s_name)}</td>'
                    f'<td class="sk-attr"><span class="attr-chip">{_esc(s_attr)}</span></td>'
                    f'<td class="sk-bonus">{_esc(s_bonus)}</td>'
                    f'<td class="sk-train">{_esc(train_short)}</td>'
                    f'<td class="sk-other">{_esc(other_disp)}</td>'
                    f"</tr>"
                )
            return "".join(rows_out)

        mid = (len(skills) + 1) // 2
        left_rows = _render_skill_rows(skills[:mid])
        right_rows = _render_skill_rows(skills[mid:])
        thead = (
            "<thead><tr>"
            "<th>Perícia</th>"
            "<th class='c'>Atrib.</th>"
            "<th class='c'>Bônus</th>"
            "<th>Treino</th>"
            "<th class='c'>Outros</th>"
            "</tr></thead>"
        )
        skills_html = (
            '<div class="skills-two-col">'
            f'<table class="skills-table">{thead}<tbody>{left_rows}</tbody></table>'
            f'<table class="skills-table">{thead}<tbody>{right_rows}</tbody></table>'
            "</div>"
            '<div class="skills-legend">* Somente treinada &nbsp;|&nbsp; + Penalidade de carga</div>'
        )

    # Tabs sections (COMBATE, HABILIDADES, RITUAIS, INVENTÁRIO, DESCRIÇÃO, etc.)
    tabs_sections_html = ""
    for tab_name, tab_data in tabs.items():
        if not isinstance(tab_data, dict):
            continue
        cards = tab_data.get("cards", [])
        fields = tab_data.get("fields", [])
        raw_text = (tab_data.get("raw_text") or "").strip()

        section_body = ""
        if fields:
            field_blocks = []
            for f in fields:
                flabel = f.get("label", "").strip()
                fval = f.get("value", "").strip()
                if not fval and not flabel:
                    continue
                field_blocks.append(
                    f'<div class="desc-field">'
                    f'<div class="desc-label">{_esc(flabel or "Campo")}</div>'
                    f'<div class="desc-value">{_nl2br(fval) if fval else "<em>(vazio)</em>"}</div>'
                    f"</div>"
                )
            section_body += "".join(field_blocks)

        if cards:
            card_blocks = []
            for c in cards:
                title = c.get("title", "").strip()
                subtitle = c.get("subtitle", "").strip()
                body = _clean_card_body(c.get("body", ""))
                if not (title or subtitle or body):
                    continue
                card_blocks.append(
                    f'<div class="item-card">'
                    f'<div class="item-title">{_esc(title)}'
                    + (f' <span class="item-sub">{_esc(subtitle)}</span>' if subtitle else "")
                    + "</div>"
                    + (f'<div class="item-body">{_nl2br(body)}</div>' if body else "")
                    + "</div>"
                )
            section_body += "".join(card_blocks)

        if not section_body and raw_text:
            section_body = f'<div class="raw-text">{_nl2br(raw_text)}</div>'

        if not section_body:
            section_body = '<p class="empty-msg">Nenhum registro nesta aba.</p>'

        tabs_sections_html += f"""
        <section class="sheet-section">
            <h2>{_esc(tab_name)}</h2>
            {section_body}
        </section>
        """

    return f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="UTF-8">
<title>{_esc(name)} — Ficha C.R.I.S.</title>
<style>
  @page {{
    size: A4;
    margin: 12mm;
  }}
  * {{
    box-sizing: border-box;
  }}
  body {{
    font-family: "Segoe UI", Arial, sans-serif;
    color: #1a1a24;
    background: #ffffff;
    margin: 0;
    padding: 20px;
    font-size: 12px;
    line-height: 1.45;
  }}
  .container {{
    max-width: 900px;
    margin: 0 auto;
  }}
  .header {{
    display: flex;
    gap: 18px;
    align-items: center;
    background: #14141f;
    color: #f4f4f8;
    padding: 16px 20px;
    border-radius: 10px;
    margin-bottom: 16px;
  }}
  .portrait {{
    width: 92px;
    height: 92px;
    border-radius: 8px;
    object-fit: cover;
    border: 2px solid #7c3aed;
    flex-shrink: 0;
    background: #232334;
  }}
  .portrait.placeholder {{
    display: flex;
    align-items: center;
    justify-content: center;
    color: #9ca3af;
    font-size: 11px;
  }}
  .header-info {{
    flex: 1;
  }}
  .header-info h1 {{
    margin: 0 0 6px 0;
    font-size: 22px;
    color: #ffffff;
  }}
  .meta-grid {{
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 6px 14px;
    font-size: 12px;
    color: #d1d5db;
  }}
  .meta-grid strong {{
    color: #c4b5fd;
  }}
  .sheet-section {{
    margin-bottom: 16px;
    page-break-inside: avoid;
  }}
  .sheet-section h2 {{
    font-size: 14px;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    color: #4c1d95;
    border-bottom: 2px solid #7c3aed;
    padding-bottom: 4px;
    margin: 0 0 10px 0;
  }}
  .attr-grid {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(90px, 1fr));
    gap: 8px;
    margin-bottom: 10px;
  }}
  .attr-box {{
    border: 1px solid #d1d5db;
    border-radius: 8px;
    padding: 8px;
    text-align: center;
    background: #f9fafb;
  }}
  .attr-label {{
    font-size: 10px;
    font-weight: 700;
    color: #4b5563;
    text-transform: uppercase;
  }}
  .attr-value {{
    font-size: 20px;
    font-weight: 800;
    color: #111827;
  }}
  .stats-grid {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
    gap: 8px;
    margin-bottom: 10px;
  }}
  .stat-pill {{
    border: 1px solid #e5e7eb;
    border-radius: 6px;
    padding: 6px 10px;
    background: #f3f4f6;
    display: flex;
    justify-content: space-between;
    gap: 8px;
  }}
  .stat-k {{
    font-weight: 600;
    color: #374151;
  }}
  .stat-v {{
    font-weight: 700;
    color: #111827;
  }}
  .misc-box {{
    border: 1px solid #e5e7eb;
    border-radius: 6px;
    padding: 10px 12px;
    background: #fafafa;
  }}
  .misc-item {{
    margin-bottom: 4px;
  }}
  .skills-two-col {{
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 10px;
    align-items: start;
  }}
  .skills-table {{
    width: 100%;
    border-collapse: collapse;
    font-size: 10.5px;
  }}
  .skills-table th, .skills-table td {{
    border: 1px solid #e5e7eb;
    padding: 3px 5px;
    text-align: left;
  }}
  .skills-table th {{
    background: #ede9fe;
    color: #3b0764;
    font-weight: 700;
    font-size: 10px;
    text-transform: uppercase;
  }}
  .skills-table th.c, .skills-table td.sk-attr, .skills-table td.sk-bonus, .skills-table td.sk-other {{
    text-align: center;
  }}
  .skills-table tr:nth-child(even) {{
    background: #fafafa;
  }}
  .skills-table tr.skill-trained {{
    background: #f5f3ff;
  }}
  .skills-table tr.skill-trained .sk-name,
  .skills-table tr.skill-trained .sk-bonus {{
    font-weight: 700;
    color: #3b0764;
  }}
  .attr-chip {{
    display: inline-block;
    padding: 1px 4px;
    border-radius: 4px;
    background: #e5e7eb;
    color: #374151;
    font-weight: 700;
    font-size: 9.5px;
  }}
  .skills-legend {{
    margin-top: 5px;
    font-size: 9.5px;
    color: #6b7280;
  }}
  .item-card {{
    border: 1px solid #d1d5db;
    border-left: 4px solid #7c3aed;
    border-radius: 6px;
    padding: 8px 10px;
    margin-bottom: 8px;
    background: #ffffff;
    page-break-inside: avoid;
  }}
  .item-title {{
    font-weight: 700;
    font-size: 13px;
    color: #111827;
    margin-bottom: 3px;
  }}
  .item-sub {{
    font-weight: 400;
    font-size: 11px;
    color: #6b7280;
    margin-left: 6px;
  }}
  .item-body {{
    color: #374151;
    white-space: normal;
  }}
  .desc-field {{
    margin-bottom: 10px;
    page-break-inside: avoid;
  }}
  .desc-label {{
    font-weight: 700;
    color: #4c1d95;
    margin-bottom: 3px;
  }}
  .desc-value {{
    border: 1px solid #e5e7eb;
    border-radius: 6px;
    padding: 8px 10px;
    background: #fafafa;
  }}
  .raw-text, .raw-block {{
    white-space: pre-wrap;
    font-family: inherit;
    background: #fafafa;
    border: 1px solid #e5e7eb;
    border-radius: 6px;
    padding: 10px;
  }}
  .empty-msg {{
    color: #6b7280;
    font-style: italic;
    margin: 4px 0;
  }}
  .footer {{
    margin-top: 20px;
    padding-top: 8px;
    border-top: 1px solid #e5e7eb;
    font-size: 10px;
    color: #6b7280;
    display: flex;
    justify-content: space-between;
  }}
</style>
</head>
<body>
<div class="container">
  <header class="header">
    {portrait_html}
    <div class="header-info">
      <h1>{_esc(name)}</h1>
      <div class="meta-grid">
        <div><strong>Jogador:</strong> {_esc(jogador or "—")}</div>
        <div><strong>Origem:</strong> {_esc(origem or "—")}</div>
        <div><strong>Classe:</strong> {_esc(classe or "—")}</div>
      </div>
    </div>
  </header>

  <section class="sheet-section">
    <h2>Atributos e Status</h2>
    {attr_html}
    {vitals_html}
    {misc_html}
  </section>

  {f'<section class="sheet-section"><h2>Perícias</h2>{skills_html}</section>' if skills_html else ''}

  {tabs_sections_html}

  <footer class="footer">
    <span>Exportado do C.R.I.S. em {_esc(exported_at)}</span>
    <span>ID: {_esc(agent_id)} | {_esc(url)}</span>
  </footer>
</div>
</body>
</html>
"""


def save_sheet_files(
    output_root: Path,
    sheet: Dict[str, Any],
    portrait_bytes: Optional[bytes],
    portrait_ext: str,
    save_json: bool = True,
    save_html: bool = True,
    save_image: bool = True,
) -> Dict[str, str]:
    header = sheet.get("header", {})
    raw_name = header.get("personagem") or sheet.get("card_name") or "Agente"
    agent_id = sheet.get("id", "sem_id")
    safe_base = sanitize_filename(raw_name)

    folder = output_root / safe_base
    if folder.exists():
        folder = output_root / f"{safe_base}_{agent_id[:6]}"
    folder.mkdir(parents=True, exist_ok=True)

    paths: Dict[str, str] = {"folder": str(folder)}

    portrait_data_uri = ""
    if portrait_bytes:
        ext = portrait_ext.lstrip(".") or "png"
        mime = "image/jpeg" if ext.lower() in ("jpg", "jpeg") else f"image/{ext.lower()}"
        b64 = base64.b64encode(portrait_bytes).decode("ascii")
        portrait_data_uri = f"data:{mime};base64,{b64}"
        if save_image:
            img_path = folder / f"retrato.{ext}"
            img_path.write_bytes(portrait_bytes)
            paths["image"] = str(img_path)

    if save_json:
        json_path = folder / f"{safe_base}_dados.json"
        json_path.write_text(
            json.dumps(sheet, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        paths["json"] = str(json_path)

    html_content = build_sheet_html(sheet, portrait_data_uri=portrait_data_uri)
    html_path = folder / f"{safe_base}_ficha.html"
    if save_html:
        html_path.write_text(html_content, encoding="utf-8")
        paths["html"] = str(html_path)

    paths["html_content"] = html_content
    paths["pdf_target"] = str(folder / f"{safe_base}_ficha.pdf")
    return paths


def write_catalog_index(output_root: Path, exported_items: List[Dict[str, Any]]) -> Path:
    now_str = datetime.now().strftime("%d/%m/%Y %H:%M")
    cards_html = ""
    for item in exported_items:
        name = item.get("name", "Agente")
        classe = item.get("class", "")
        rel_pdf = item.get("rel_pdf", "")
        rel_html = item.get("rel_html", "")
        rel_json = item.get("rel_json", "")
        rel_img = item.get("rel_img", "")

        img_tag = (
            f'<img src="{_esc(rel_img)}" alt="{_esc(name)}">'
            if rel_img
            else '<div class="no-img">Sem Foto</div>'
        )

        links = []
        if rel_pdf:
            links.append(f'<a class="btn primary" href="{_esc(rel_pdf)}" target="_blank">Abrir PDF</a>')
        if rel_html:
            links.append(f'<a class="btn" href="{_esc(rel_html)}" target="_blank">Ver Ficha HTML</a>')
        if rel_json:
            links.append(f'<a class="btn" href="{_esc(rel_json)}" target="_blank">Dados JSON</a>')

        cards_html += f"""
        <div class="card">
          {img_tag}
          <div class="card-body">
            <h3>{_esc(name)}</h3>
            <p class="sub">{_esc(classe or "Ordem Paranormal")}</p>
            <div class="actions">{"".join(links)}</div>
          </div>
        </div>
        """

    index_html = f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="UTF-8">
<title>Backup C.R.I.S. — Catálogo de Fichas</title>
<style>
  body {{
    font-family: "Segoe UI", Arial, sans-serif;
    background: #0f1018;
    color: #f3f4f6;
    margin: 0;
    padding: 28px;
  }}
  .wrap {{
    max-width: 1100px;
    margin: 0 auto;
  }}
  h1 {{
    margin: 0 0 6px 0;
    color: #ffffff;
  }}
  .subtitle {{
    color: #9ca3af;
    margin-bottom: 24px;
  }}
  .grid {{
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(260px, 1fr));
    gap: 16px;
  }}
  .card {{
    background: #1a1b26;
    border: 1px solid #2e3044;
    border-radius: 10px;
    overflow: hidden;
    display: flex;
    flex-direction: column;
  }}
  .card img, .no-img {{
    width: 100%;
    height: 170px;
    object-fit: cover;
    background: #13141d;
  }}
  .no-img {{
    display: flex;
    align-items: center;
    justify-content: center;
    color: #6b7280;
  }}
  .card-body {{
    padding: 14px;
    flex: 1;
    display: flex;
    flex-direction: column;
  }}
  .card-body h3 {{
    margin: 0 0 4px 0;
    font-size: 17px;
  }}
  .sub {{
    margin: 0 0 12px 0;
    color: #a78bfa;
    font-size: 13px;
  }}
  .actions {{
    margin-top: auto;
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
  }}
  .btn {{
    text-decoration: none;
    padding: 6px 10px;
    border-radius: 6px;
    font-size: 12px;
    background: #2b2d42;
    color: #e5e7eb;
  }}
  .btn.primary {{
    background: #7c3aed;
    color: #ffffff;
    font-weight: 600;
  }}
  .btn:hover {{
    opacity: 0.9;
  }}
</style>
</head>
<body>
<div class="wrap">
  <h1>Backup C.R.I.S. — Minhas Fichas ({len(exported_items)})</h1>
  <p class="subtitle">Exportado em {now_str}</p>
  <div class="grid">
    {cards_html}
  </div>
</div>
</body>
</html>
"""
    index_path = output_root / "index.html"
    index_path.write_text(index_html, encoding="utf-8")

    summary_path = output_root / "resumo_backup.json"
    summary_path.write_text(
        json.dumps(
            {
                "exported_at": now_str,
                "total": len(exported_items),
                "agents": exported_items,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    return index_path
