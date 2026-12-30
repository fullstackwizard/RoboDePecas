#!/usr/bin/env python3
"""
Verificador Atal v2 — Busca no Mercado Livre
=============================================
Acessa o Mercado Livre para verificar se cada peça tem anúncios reais.
O ML tem produtos reais com fotos, preços e títulos — links confiáveis.

USO:
  python verificador_atal_v2.py

REQUISITOS:
  pip install requests beautifulsoup4

SAÍDA:
  resultado_ml.json  — resultado completo
"""

import json, time, random, os, re, signal, sys
from urllib.parse import quote

try:
    import requests
    from bs4 import BeautifulSoup
except ImportError:
    print("Instale: pip install requests beautifulsoup4")
    sys.exit(1)

# ── Configuração ──────────────────────────────────────────────────────────────
INPUT_FILE  = "catalogo_dados.json"   # exportado do HTML
OUTPUT_FILE = "resultado_ml.json"     # resultado final
PROGRESS_SAVE = 10                    # salvar a cada N itens
PAUSA_MIN = 2.0                       # pausa mínima entre requests (segundos)
PAUSA_MAX = 4.5                       # pausa máxima

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "pt-BR,pt;q=0.9",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

# ── Controle de interrupção ───────────────────────────────────────────────────
interrupted = False
def handle_sigint(sig, frame):
    global interrupted
    print("\n\n⚠️  Interrompido! Salvando progresso...")
    interrupted = True
signal.signal(signal.SIGINT, handle_sigint)

# ── Funções ───────────────────────────────────────────────────────────────────

def build_keyword(item):
    """Constrói keyword de busca para o item."""
    cm   = (item.get("cm") or "").strip()
    nome = (item.get("nome") or item.get("dc") or "").strip()

    # Palavras-chave do nome (primeiras 4-5 palavras relevantes)
    palavras = nome.split()
    # Remover palavras muito genéricas de início se o CM for bom
    kw_nome = " ".join(palavras[:5])

    # Se CM é curto e específico, combinar CM + início do nome
    if cm and 2 < len(cm) <= 15 and "nan" not in cm.lower() and "/" not in cm:
        return f"{kw_nome} {cm}"
    elif cm and "/" in cm:
        # Usar só a primeira parte do CM composto
        return f"{kw_nome} {cm.split('/')[0].strip()}"

    # Sem CM útil: só o nome (5 palavras)
    return kw_nome


def build_ml_url(keyword):
    """Monta URL de busca no Mercado Livre."""
    kw_encoded = quote(keyword).replace("%20", "-")
    return f"https://lista.mercadolivre.com.br/{kw_encoded}_PublicationTypeItem"


def buscar_mercadolivre(session, keyword, url):
    """
    Busca no Mercado Livre e retorna resultado real.
    Retorna dict com: encontrado, qtd_resultados, produtos (lista), url, http_status
    """
    resultado = {
        "site": "Mercado Livre",
        "url": url,
        "keyword": keyword,
        "encontrado": False,
        "qtd_resultados": 0,
        "produtos": [],       # lista de {titulo, url, preco}
        "http_status": None,
        "erro": None,
    }

    try:
        r = session.get(url, headers=HEADERS, timeout=20, allow_redirects=True)
        resultado["http_status"] = r.status_code

        if r.status_code != 200:
            resultado["erro"] = f"HTTP {r.status_code}"
            return resultado

        soup = BeautifulSoup(r.text, "html.parser")

        # Verificar se há resultados (ML mostra "X resultados" ou lista de produtos)
        # Checar pelo número de resultados
        spans_qtd = soup.find_all("span", class_=re.compile(r"ui-search-search-result__quantity"))
        qtd_text = ""
        for s in spans_qtd:
            t = s.get_text(strip=True)
            if t:
                qtd_text = t
                break

        # Verificar "nenhum resultado" / "sem resultados"
        no_results = soup.find(class_=re.compile(r"ui-search-rescue|no-results|empty"))
        if no_results:
            resultado["encontrado"] = False
            resultado["qtd_resultados"] = 0
            return resultado

        # Buscar produtos listados
        items = soup.find_all("li", class_=re.compile(r"ui-search-layout__item"))

        produtos = []
        for li in items[:5]:  # máx 5 produtos
            titulo_el = li.find(class_=re.compile(r"ui-search-item__title|poly-component__title"))
            preco_el  = li.find(class_=re.compile(r"andes-money-amount__fraction"))
            link_el   = li.find("a", href=True)

            titulo = titulo_el.get_text(strip=True) if titulo_el else ""
            preco  = preco_el.get_text(strip=True) if preco_el else ""
            link   = link_el["href"] if link_el else ""
            # Limpar link (ML usa links rastreados)
            if link and "?" in link:
                link = link.split("?")[0]

            if titulo:
                produtos.append({
                    "titulo": titulo,
                    "preco": f"R$ {preco}" if preco else "",
                    "url": link,
                })

        if produtos:
            resultado["encontrado"] = True
            resultado["qtd_resultados"] = len(produtos)
            resultado["produtos"] = produtos
        else:
            # Checar se a página tem conteúdo mas sem itens estruturados
            # (pode ser página de busca alternativa do ML)
            h1 = soup.find("h1")
            if h1:
                texto_h1 = h1.get_text(strip=True).lower()
                if "não encontramos" in texto_h1 or "sem resultado" in texto_h1:
                    resultado["encontrado"] = False
                else:
                    resultado["encontrado"] = False  # sem produtos estruturados

    except requests.Timeout:
        resultado["erro"] = "timeout"
    except Exception as e:
        resultado["erro"] = str(e)[:100]

    return resultado


def salvar_progresso(resultados, arquivo=OUTPUT_FILE):
    """Salva resultados no arquivo JSON."""
    with open(arquivo, "w", encoding="utf-8") as f:
        json.dump(resultados, f, ensure_ascii=False, indent=2)


def carregar_progresso(arquivo=OUTPUT_FILE):
    """Carrega resultados já processados."""
    if os.path.exists(arquivo):
        with open(arquivo, encoding="utf-8") as f:
            return json.load(f)
    return []


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    print("=" * 60)
    print("  Verificador Atal v2 — Mercado Livre")
    print("=" * 60)

    # Carregar catálogo
    if not os.path.exists(INPUT_FILE):
        print(f"\n❌ Arquivo '{INPUT_FILE}' não encontrado.")
        print("   Exporte o catálogo do HTML (aba Importar JSON → botão Exportar)")
        sys.exit(1)

    with open(INPUT_FILE, encoding="utf-8") as f:
        catalogo = json.load(f)

    total = len(catalogo)
    print(f"\n📦 {total} peças no catálogo")

    # Carregar progresso anterior
    resultados = carregar_progresso()
    ids_prontos = {r["id"] for r in resultados}
    pendentes   = [item for item in catalogo if item.get("id") not in ids_prontos]

    print(f"✅ {len(ids_prontos)} já verificadas")
    print(f"⏳ {len(pendentes)} pendentes")

    if not pendentes:
        print("\n✅ Tudo verificado! Veja resultado_ml.json")
        return

    print(f"\n▶️  Iniciando... (Ctrl+C para pausar e salvar)\n")

    session = requests.Session()
    session.headers.update(HEADERS)

    for i, item in enumerate(pendentes, 1):
        if interrupted:
            break

        item_id  = item.get("id", "?")
        keyword  = build_keyword(item)
        url      = build_ml_url(keyword)

        print(f"[{i}/{len(pendentes)}] #{item_id} — {keyword[:55]}", end="", flush=True)

        res_ml = buscar_mercadolivre(session, keyword, url)

        status = "✅" if res_ml["encontrado"] else "❌"
        qtd    = res_ml["qtd_resultados"]
        print(f" {status} {qtd} produto(s)")

        if res_ml["encontrado"] and res_ml["produtos"]:
            for p in res_ml["produtos"][:2]:
                print(f"   └ {p['titulo'][:60]} {p['preco']}")

        # Montar entrada de resultado
        entrada = {
            "id": item_id,
            "cm": item.get("cm", ""),
            "nome": item.get("nome", item.get("dc", "")),
            "cat": item.get("cat", ""),
            "keyword": keyword,
            "url_busca": url,
            "encontrado": res_ml["encontrado"],
            "qtd_resultados": res_ml["qtd_resultados"],
            "produtos": res_ml["produtos"],
            "http_status": res_ml["http_status"],
            "erro": res_ml["erro"],
        }

        resultados.append(entrada)

        # Salvar progresso
        if i % PROGRESS_SAVE == 0:
            salvar_progresso(resultados)
            print(f"  💾 Progresso salvo ({len(resultados)} itens)")

        # Pausa entre requests
        if i < len(pendentes) and not interrupted:
            time.sleep(random.uniform(PAUSA_MIN, PAUSA_MAX))

    # Salvar resultado final
    salvar_progresso(resultados)

    # Resumo
    encontrados = sum(1 for r in resultados if r["encontrado"])
    nao_enc     = len(resultados) - encontrados

    print("\n" + "=" * 60)
    print(f"  ✅ Encontradas no ML : {encontrados}")
    print(f"  ❌ Não encontradas   : {nao_enc}")
    print(f"  📊 Total verificado  : {len(resultados)}")
    print(f"\n  💾 Resultado em: {OUTPUT_FILE}")
    print("=" * 60)

    if interrupted:
        print("\n⚠️  Verificação pausada. Rode novamente para continuar.")
    else:
        print("\n✅ Verificação completa!")

    print("\n📋 Próximo passo:")
    print("   Abra o HTML do catálogo → aba 'Importar JSON'")
    print(f"   Cole o conteúdo de '{OUTPUT_FILE}' e clique em Importar")


if __name__ == "__main__":
    main()
