"""
Consolidação de atendimentos de loja.

Lê os arquivos de atendimento (.csv, .xlsx, .txt) de uma pasta, padroniza
colunas/tipos, calcula tempo de espera e de atendimento e grava uma base
única em CSV, pronta para o Power BI.

Uso:
    python consolidar_atendimentos.py                  # usa ./data
    python consolidar_atendimentos.py --pasta ./data --saida ./data/base_final.csv
"""

from __future__ import annotations

import argparse
import re
import unicodedata
from pathlib import Path

import pandas as pd

# ==============================
# Configuração
# ==============================

EXTENSOES = {".csv", ".xlsx", ".txt"}

# Relativa ao próprio script, não ao diretório de onde ele foi chamado,
# para o script rodar de qualquer lugar.
PASTA_PADRAO = Path(__file__).resolve().parent / "data"

# nome de origem -> nome padronizado
RENOMEAR_COLUNAS = {
    "anomes": "ano_do_mes",
    "data": "data_atendimento",
    "data_atendimento_iso": "data_atendimento",
    "snh": "senha",
    "re": "matricula",
    "login": "matricula",
    "nomeloja": "nome_loja",
    "nome_da_loja": "nome_loja",
    "fl_satus": "status",          # typo existe na origem (xlsx)
    "checkinsegundos": "checkin",
    "hrinisegundos": "hrini",
    "hrfimsegundos": "hrfim",
    "checkin_iso": "checkin",
    "hrini_iso": "hrini",
    "hrfim_iso": "hrfim",
}

# valor de origem (minúsculo) -> status padronizado
# Cada arquivo usa uma codificação. O valor original fica em status_origem.
DE_PARA_STATUS = {
    "concluido": "concluido",
    "concl": "concluido",
    "1": "concluido",
    "abandonado": "abandonado",
    "desistido": "abandonado",
    "dstdo": "abandonado",
    "0": "abandonado",
}

# nome de loja já limpo -> nome padronizado
DE_PARA_LOJA = {
    "loja dias davila": "loja_dias_davila",
    "loja d avila": "loja_dias_davila",
    "loja jau": "loja_jau",
    "loja ja": "loja_jau",            # arquivo .txt vem com o "ú" corrompido
    "loja m tatuape": "loja_tatuape",
    "loja tatuape": "loja_tatuape",
    "loja santa cruz": "loja_santa_cruz",
}

# A ordem das 12 primeiras colunas é fixa: a consulta do Power BI lê o CSV com
# Columns=12, então coluna nova no meio derruba a leitura. Novas vão no fim.
COLUNAS_FINAIS = [
    "ano_do_mes", "data_atendimento", "senha", "checkin", "hrini", "hrfim",
    "status", "matricula", "nome_loja", "tempo_espera(m)",
    "tempo_atendimento(m)", "tipo_atendimento",
    # para usar estas no Power BI, mudar Columns para 14 no Power Query
    "status_origem", "arquivo_origem",
]

# ==============================
# Leitura
# ==============================


def parece_base_consolidada(df: pd.DataFrame) -> bool:
    """A saída na pasta de origem seria lida como entrada e dobraria o volume.
    Excluir pelo nome falha quando --saida aponta para fora, daí a checagem
    pelo conteúdo."""
    return {"arquivo_origem", "tipo_atendimento"}.issubset(df.columns)


def ler_arquivo(caminho: Path) -> pd.DataFrame:
    """Lê csv, xlsx ou txt como texto. A conversão de tipo vem depois, em um
    lugar só, para não depender do que o pandas inferiu."""
    if caminho.suffix == ".xlsx":
        return pd.read_excel(caminho, dtype=str)
    if caminho.suffix == ".csv":
        # sep=None + engine="python" detecta o separador (; ou ,)
        return pd.read_csv(caminho, sep=None, engine="python",
                           encoding="utf-8-sig", dtype=str)
    # .txt: separado por tab; tenta utf-8 e cai para latin-1
    for encoding in ("utf-8-sig", "latin-1"):
        try:
            return pd.read_csv(caminho, sep="\t", encoding=encoding, dtype=str)
        except UnicodeDecodeError:
            continue
    raise ValueError(f"Não foi possível ler {caminho.name}")


# ==============================
# Padronização
# ==============================


def sem_acento(texto: str) -> str:
    """Remove acentos e qualquer caractere que não seja letra, número ou espaço.
    Também elimina o caractere de substituição (U+FFFD) do arquivo .txt."""
    texto = re.sub(r"[`'\u00b4\u2019]", "", str(texto).lower())   # Loja Dias D`avila
    texto = unicodedata.normalize("NFD", texto)
    texto = "".join(c for c in texto if unicodedata.category(c) != "Mn")
    texto = re.sub(r"[^a-z0-9 ]+", " ", texto)
    return re.sub(r"\s+", " ", texto).strip()


def padronizar_loja(nome: object, nao_mapeadas: set) -> str:
    """Normaliza o nome da loja para o padrão loja_<nome>."""
    if pd.isna(nome) or str(nome).strip() == "":
        return "loja_nao_identificada"

    limpo = sem_acento(nome)
    limpo = re.sub(r"^lj\b", "loja", limpo)
    limpo = re.sub(r"\bsta\b|\bst\b", "santa", limpo)
    limpo = re.sub(r"\bm\b", "", limpo)          # "Loja M. Tatuapé"
    limpo = re.sub(r"\s+", " ", limpo).strip()

    if limpo in DE_PARA_LOJA:
        return DE_PARA_LOJA[limpo]

    # Loja fora do de-para: vira aviso em vez de virar loja nova.
    nao_mapeadas.add(f"{nome} -> {limpo}")
    resultado = limpo.replace(" ", "_")
    return resultado if resultado.startswith("loja_") else f"loja_{resultado}"


def padronizar_datas(df: pd.DataFrame) -> pd.DataFrame:
    """Converte data e horários, detectando o formato por coluna.

    dayfirst=True aplicado a tudo inverte dia/mês nas datas ISO do xlsx
    (2025-12-01 vira 2025-01-12).
    """
    bruto = df["data_atendimento"].astype("string").str.strip()

    if bruto.str.fullmatch(r"\d{8}").fillna(False).all():          # 20251108
        df["data_atendimento"] = pd.to_datetime(bruto, format="%Y%m%d", errors="coerce")
    elif bruto.str.contains("/", na=False).any():                   # 01/10/2025
        df["data_atendimento"] = pd.to_datetime(bruto, dayfirst=True, errors="coerce")
    else:                                                           # ISO-8601
        df["data_atendimento"] = pd.to_datetime(bruto, format="ISO8601", errors="coerce")

    for col in ("checkin", "hrini", "hrfim"):
        if col not in df.columns:
            continue
        valores = df[col].astype("string").str.strip()
        if valores.str.fullmatch(r"\d+(\.0+)?").fillna(False).all():
            # segundos desde a meia-noite do dia do atendimento
            segundos = pd.to_numeric(valores, errors="coerce")
            df[col] = df["data_atendimento"] + pd.to_timedelta(segundos, unit="s")
        elif valores.str.contains("/", na=False).any():
            df[col] = pd.to_datetime(valores, dayfirst=True, errors="coerce")
        else:
            df[col] = pd.to_datetime(valores, format="ISO8601", errors="coerce")

    return df


def padronizar_matricula(serie: pd.Series) -> pd.Series:
    """'32430-8' e '142732.00' viram '324308' e '142732'.

    Matrícula ausente vem como '-' (csv), vazio (txt) ou 0 (xlsx). Todos nulos.
    """
    limpa = (
        serie.astype("string").str.strip()
        .str.replace(r"\.0+$", "", regex=True)
        .str.replace(r"\D", "", regex=True)
    )
    return limpa.replace({"": pd.NA, "0": pd.NA})


def tratar(df: pd.DataFrame, origem: str, nao_mapeadas: set) -> pd.DataFrame:
    df.columns = [c.strip().lower().lstrip("﻿") for c in df.columns]
    df = df.rename(columns=RENOMEAR_COLUNAS)

    df = padronizar_datas(df)
    df["matricula"] = padronizar_matricula(df["matricula"])
    df["nome_loja"] = df["nome_loja"].apply(lambda x: padronizar_loja(x, nao_mapeadas))
    df["senha"] = df["senha"].astype("string").str.strip()
    df["ano_do_mes"] = pd.to_numeric(df["ano_do_mes"], errors="coerce").astype("Int64")

    # status: guarda o valor original e cria o padronizado
    df["status_origem"] = df["status"].astype("string").str.strip()
    chave = df["status_origem"].str.lower()
    df["status"] = chave.map(DE_PARA_STATUS).astype("string")
    df["tipo_atendimento"] = df["status"].map(
        {"concluido": "atendido", "abandonado": "abandonado"}
    ).astype("string")

    # tempos em minutos; negativo (hora fora de ordem) vira nulo
    df["tempo_espera(m)"] = (df["hrini"] - df["checkin"]).dt.total_seconds() / 60
    df["tempo_atendimento(m)"] = (df["hrfim"] - df["hrini"]).dt.total_seconds() / 60
    for col in ("tempo_espera(m)", "tempo_atendimento(m)"):
        df.loc[df[col] < 0, col] = pd.NA
        df[col] = df[col].astype("Float64").round(2)

    df["arquivo_origem"] = origem
    return df.reindex(columns=COLUNAS_FINAIS)


# ==============================
# Conferência
# ==============================


def relatorio_qualidade(df: pd.DataFrame) -> pd.DataFrame:
    """Nulos por coluna. Para colunas de texto, string vazia também conta."""
    linhas = []
    for col in df.columns:
        serie = df[col]
        nulos = int(serie.isna().sum())
        vazios = 0
        if serie.dtype == "object" or str(serie.dtype) in ("string", "str"):
            vazios = int((serie.fillna("x").astype(str).str.strip() == "").sum())
        total = nulos + vazios
        linhas.append({
            "coluna": col, "nulos": nulos, "vazios": vazios,
            "total": total, "%": round(total / len(df) * 100, 2),
        })
    return pd.DataFrame(linhas).sort_values("total", ascending=False)


def conferir(base: pd.DataFrame, linhas_por_arquivo: dict) -> None:
    print("\n" + "=" * 70)
    print("CONFERÊNCIA")
    print("=" * 70)

    esperado = sum(linhas_por_arquivo.values())
    print(f"\nLinhas lidas por arquivo: {linhas_por_arquivo}")
    print(f"Esperado: {esperado} | Consolidado: {len(base)} | "
          f"{'OK' if esperado == len(base) else 'DIVERGENTE'}")

    duplicadas = base.duplicated(
        subset=["data_atendimento", "senha", "nome_loja", "checkin"]).sum()
    print(f"Duplicatas (data+senha+loja+checkin): {duplicadas}")

    print("\nStatus:")
    print(base.groupby(["status", "status_origem"], dropna=False)
              .size().to_string())

    print("\nAtendimentos por loja e mês:")
    print(pd.crosstab(base["nome_loja"], base["ano_do_mes"], margins=True).to_string())

    print("\nQualidade dos dados:")
    print(relatorio_qualidade(base).to_string(index=False))

    atendidos = base["tipo_atendimento"].eq("atendido")
    print(f"\nTotal de check-ins:            {len(base)}")
    print(f"Atendidos:                     {atendidos.sum()} "
          f"({atendidos.mean() * 100:.2f}%)")
    print(f"Abandonos:                     {(~atendidos).sum()}")
    print(f"Tempo médio de espera (min):   {base['tempo_espera(m)'].mean():.2f}")
    print("Tempo médio de atendimento (min, só atendidos): "
          f"{base.loc[atendidos, 'tempo_atendimento(m)'].mean():.2f}")


# ==============================
# Execução
# ==============================


def main() -> None:
    parser = argparse.ArgumentParser(description="Consolida os arquivos de atendimento.")
    parser.add_argument("--pasta", default=PASTA_PADRAO, type=Path,
                        help=f"pasta com os arquivos de origem (padrão: {PASTA_PADRAO})")
    parser.add_argument("--saida", default=None, type=Path,
                        help="caminho do CSV final (padrão: <pasta>/base_final.csv)")
    args = parser.parse_args()

    pasta: Path = args.pasta
    saida: Path = args.saida or pasta / "base_final.csv"

    if not pasta.is_dir():
        raise SystemExit(
            f"Pasta não encontrada: {pasta.resolve()}\n"
            f"Coloque os arquivos de origem em {PASTA_PADRAO} "
            f"ou informe a pasta com --pasta."
        )

    saida_resolvida = saida.resolve()
    arquivos = sorted(
        p for p in pasta.iterdir()
        if p.suffix.lower() in EXTENSOES and p.resolve() != saida_resolvida
    )
    if not arquivos:
        raise SystemExit(f"Nenhum arquivo {sorted(EXTENSOES)} em {pasta.resolve()}")

    partes, linhas_por_arquivo, nao_mapeadas = [], {}, set()

    for arquivo in arquivos:
        print(f"\nLendo {arquivo.name} ...", end=" ")
        bruto = ler_arquivo(arquivo)
        if parece_base_consolidada(bruto):
            print("ignorado (já é uma base consolidada)")
            continue
        linhas_por_arquivo[arquivo.name] = len(bruto)
        print(f"{len(bruto)} linhas | colunas: {list(bruto.columns)}")
        partes.append(tratar(bruto, arquivo.name, nao_mapeadas))

    base = pd.concat(partes, ignore_index=True)

    if nao_mapeadas:
        print("\nAVISO - nomes de loja fora do de-para (confira DE_PARA_LOJA):")
        for item in sorted(nao_mapeadas):
            print(f"  - {item}")

    saida.parent.mkdir(parents=True, exist_ok=True)
    # decimal=",": com ponto, o Power BI e o Excel em pt-BR leem 17.91 como 1791
    # e as médias de tempo saem ~60x maiores.
    base.to_csv(saida, index=False, sep=";", encoding="utf-8-sig", decimal=",")

    conferir(base, linhas_por_arquivo)
    print(f"\nArquivo gerado: {saida.resolve()}")


if __name__ == "__main__":
    main()
