#!/usr/bin/env python3
"""
Verificador de Peças — Atal Distribuidora
==========================================
Busca cada peça nos 4 sites de referência e salva o resultado em JSON.

Uso:
    pip install requests beautifulsoup4
    python verificador_atal.py

Saída:
    resultado_verificacao.json  → cole no HTML na aba "Importar JSON"

Parâmetros ajustáveis no topo do arquivo.
"""

import json, time, re, sys, os, random
from datetime import datetime
from pathlib import Path

try:
    import requests
    from bs4 import BeautifulSoup
except ImportError:
    print("Instale as dependências:")
    print("  pip install requests beautifulsoup4")
    sys.exit(1)

# ─────────────────────────────────────────────
# CONFIGURAÇÃO
# ─────────────────────────────────────────────
CATALOGO_JSON  = "catalogo_dados.json"   # Exportar do HTML e salvar aqui
RESULTADO_JSON = "resultado_verificacao.json"
LOG_FILE       = "verificacao_log.txt"

PAUSA_MIN  = 2.0   # segundos entre requisições (mínimo)
PAUSA_MAX  = 4.5   # segundos entre requisições (máximo)
TIMEOUT    = 12    # timeout por requisição
MAX_PECAS  = None  # None = todas; ex: 100 para testar

SITES = [
    {
        "nome":    "Royce",
        "busca":   "https://www.royce.com.br/busca?q={q}",
        "dominio": "royce.com.br",
        "seletores_resultado": [
            "div.product-item",
            "div.product-card",
            "li.product",
            "div.produtos",
            "div[class*='product']",
        ],
        "seletor_nome": ["h2","h3","div.product-name","span.name"],
    },
    {
        "nome":    "Densul",
        "busca":   "https://densul.com.br/busca?q={q}",
        "dominio": "densul.com.br",
        "seletores_resultado": [
            "div.product-item",
            "div.product",
            "li.item",
            "div[class*='product']",
        ],
        "seletor_nome": ["h2","h3","div.product-name","a.name"],
    },
    {
        "nome":    "RedeHDS",
        "busca":   "https://www.redehds.com/busca?q={q}",
        "dominio": "redehds.com",
        "seletores_resultado": [
            "div.produto",
            "div.product",
            "li.produto",
            "div[class*='produto']",
            "table tr",
        ],
        "seletor_nome": ["h2","h3","td.nome","div.nome"],
    },
    {
        "nome":    "Refrijet",
        "busca":   "https://refrijet.com.br/busca?q={q}",
        "dominio": "refrijet.com.br",
        "seletores_resultado": [
            "div.product-item",
            "div.product",
            "div.item",
            "li.product",
            "div[class*='produto']",
        ],
        "seletor_nome": ["h2","h3","div.product-name","span.title"],
    },
]

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "pt-BR,pt;q=0.9",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}


# ─────────────────────────────────────────────
# FUNÇÕES
# ─────────────────────────────────────────────

def build_keyword(item: dict) -> str:
    """Monta o termo de busca principal da peça."""
    cm = (item.get("cm") or "").strip()
    nome = (item.get("nome") or item.get("dc") or "")
    # Remove ; (eletroventilador)
    nome = nome.split(";")[0].split("/")[0].strip()[:60]
    if cm and len(cm) > 3 and "nan" not in cm.lower():
        return f"{cm} {nome}".strip()[:70]
    return nome


def buscar_site(site: dict, keyword: str, session: requests.Session) -> dict:
    """Busca um keyword num site e retorna o resultado."""
    url = site["busca"].format(q=requests.utils.quote(keyword))
    resultado = {
        "site":    site["nome"],
        "url":     url,
        "status":  "erro",
        "encontrado": False,
        "qtd_resultados": 0,
        "nomes_encontrados": [],
        "erro": None,
    }

    try:
        resp = session.get(url, headers=HEADERS, timeout=TIMEOUT)
        resultado["http_status"] = resp.status_code

        if resp.status_code != 200:
            resultado["status"] = f"http_{resp.status_code}"
            return resultado

        soup = BeautifulSoup(resp.text, "html.parser")

        # Tenta encontrar itens de produto com vários seletores
        items_encontrados = []
        for sel in site["seletores_resultado"]:
            els = soup.select(sel)
            if els:
                items_encontrados = els
                break

        if not items_encontrados:
            # Fallback: contar links que contenham a keyword
            kw_parts = keyword.lower().split()[:3]
            links = soup.find_all("a", href=True)
            matches = [l for l in links if any(p in (l.get_text(" ")).lower() for p in kw_parts)]
            if matches:
                items_encontrados = matches[:10]

        resultado["qtd_resultados"] = len(items_encontrados)
        resultado["encontrado"] = len(items_encontrados) > 0

        # Extrai nomes dos primeiros resultados
        nomes = []
        for el in items_encontrados[:5]:
            for sel_nome in site["seletor_nome"]:
                n = el.select_one(sel_nome)
                if n:
                    nomes.append(n.get_text(" ", strip=True)[:80])
                    break
            else:
                txt = el.get_text(" ", strip=True)[:80]
                if txt:
                    nomes.append(txt)

        resultado["nomes_encontrados"] = nomes
        resultado["status"] = "ok"

    except requests.exceptions.Timeout:
        resultado["status"] = "timeout"
        resultado["erro"]   = "Timeout"
    except requests.exceptions.ConnectionError as e:
        resultado["status"] = "conexao_erro"
        resultado["erro"]   = str(e)[:100]
    except Exception as e:
        resultado["status"] = "erro"
        resultado["erro"]   = str(e)[:100]

    return resultado


def checar_dados(item: dict) -> dict:
    """Verifica qualidade dos dados internos da peça."""
    dc = item.get("dc") or ""
    checks = {
        "descricao_ok":    len(dc) >= 20,
        "tem_dimensoes":   bool(item.get("altura") or item.get("comprimento") or item.get("largura")),
        "tem_voltagem":    bool(item.get("voltagem")),
        "tem_aplicacoes":  bool(item.get("ap")),
        "codigo_mestre_ok": bool(item.get("cm") and len(item.get("cm","")) > 2 and "nan" not in (item.get("cm","")).lower()),
        "tem_oem":         bool(item.get("oem")),
    }
    gaps = [k for k, v in checks.items() if not v]
    return {"checks": checks, "gaps": gaps, "total_gaps": len(gaps)}


def carregar_catalogo() -> list:
    """Carrega o JSON do catálogo."""
    path = Path(CATALOGO_JSON)
    if not path.exists():
        print(f"\n❌ Arquivo '{CATALOGO_JSON}' não encontrado.")
        print("   Passos:")
        print("   1. Abra o HTML do catálogo no navegador")
        print("   2. Vá na aba 'Importar JSON'")
        print("   3. Clique em 'Exportar catálogo' e salve como 'catalogo_dados.json'")
        print("      (ou o nome definido em CATALOGO_JSON no topo deste arquivo)")
        sys.exit(1)
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def carregar_progresso() -> dict:
    """Carrega resultados já processados para retomar de onde parou."""
    if Path(RESULTADO_JSON).exists():
        with open(RESULTADO_JSON, "r", encoding="utf-8") as f:
            data = json.load(f)
            if isinstance(data, list):
                return {str(r["id"]): r for r in data}
            return data
    return {}


def salvar_resultado(resultados: dict):
    lista = sorted(resultados.values(), key=lambda r: r["id"])
    with open(RESULTADO_JSON, "w", encoding="utf-8") as f:
        json.dump(lista, f, ensure_ascii=False, indent=2)


def log(msg: str):
    ts = datetime.now().strftime("%H:%M:%S")
    linha = f"[{ts}] {msg}"
    print(linha)
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(linha + "\n")


# ─────────────────────────────────────────────
# EXECUÇÃO PRINCIPAL
# ─────────────────────────────────────────────

def main():
    print("=" * 60)
    print("  Verificador de Peças — Atal Distribuidora")
    print("=" * 60)

    catalogo = carregar_catalogo()
    if MAX_PECAS:
        catalogo = catalogo[:MAX_PECAS]

    progresso = carregar_progresso()
    ja_feitos = set(progresso.keys())

    pendentes = [i for i in catalogo if str(i["id"]) not in ja_feitos]
    total     = len(catalogo)
    done_ini  = len(ja_feitos)

    log(f"Total no catálogo: {total}")
    log(f"Já verificados:    {done_ini}")
    log(f"Pendentes:         {len(pendentes)}")

    if not pendentes:
        print("\n✅ Todas as peças já foram verificadas!")
        print(f"   Resultado em: {RESULTADO_JSON}")
        return

    print(f"\nIniciando verificação de {len(pendentes)} peças...")
    print("Pressione Ctrl+C a qualquer momento — o progresso é salvo automaticamente.\n")

    session = requests.Session()
    session.headers.update(HEADERS)

    for idx, item in enumerate(pendentes, start=1):
        iid   = str(item["id"])
        kw    = build_keyword(item)
        dados = checar_dados(item)
        nome  = (item.get("nome") or item.get("dc",""))[:50]

        log(f"[{done_ini+idx}/{total}] #{item['id']} {nome[:40]} | busca: '{kw[:40]}'")

        sites_resultado = []
        for site in SITES:
            r = buscar_site(site, kw, session)
            sites_resultado.append(r)
            pausa = round(random.uniform(PAUSA_MIN, PAUSA_MAX), 1)
            encontrado_txt = "✅" if r["encontrado"] else "❌"
            log(f"  {encontrado_txt} {site['nome']:10s} | {r['qtd_resultados']} resultado(s) | pause {pausa}s")
            time.sleep(pausa)

        encontrado_em = [r["site"] for r in sites_resultado if r["encontrado"]]

        resultado = {
            "id":           item["id"],
            "ci":           item.get("ci",""),
            "cm":           item.get("cm",""),
            "cat":          item.get("cat",""),
            "nome":         item.get("nome",""),
            "keyword":      kw,
            "dados_checks": dados["checks"],
            "dados_gaps":   dados["gaps"],
            "total_gaps":   dados["total_gaps"],
            "sites":        sites_resultado,
            "encontrado_em": encontrado_em,
            "encontrado_algum": len(encontrado_em) > 0,
            "verificado_em": datetime.now().isoformat(),
        }

        progresso[iid] = resultado

        # Salvar a cada 10 peças
        if idx % 10 == 0 or idx == len(pendentes):
            salvar_resultado(progresso)
            log(f"  💾 Progresso salvo ({done_ini+idx}/{total})")

    salvar_resultado(progresso)
    total_enc = sum(1 for r in progresso.values() if r.get("encontrado_algum"))
    nao_enc   = len(progresso) - total_enc
    print("\n" + "=" * 60)
    print(f"✅ Verificação concluída!")
    print(f"   Peças verificadas:   {len(progresso)}")
    print(f"   Encontradas (≥1 site): {total_enc}")
    print(f"   Não encontradas:     {nao_enc}")
    print(f"   Resultado salvo em:  {RESULTADO_JSON}")
    print(f"   Log salvo em:        {LOG_FILE}")
    print("\n   Próximo passo:")
    print("   1. Abra o HTML do catálogo")
    print("   2. Vá na aba 'Importar JSON'")
    print(f"   3. Cole o conteúdo de '{RESULTADO_JSON}'")
    print("=" * 60)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n\n⏸  Interrompido pelo usuário. Progresso foi salvo.")
        print(f"   Rode novamente para continuar de onde parou.")
