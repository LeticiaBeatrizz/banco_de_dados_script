import os
from pathlib import Path

import pandas as pd
import pymysql

pasta = Path(__file__).resolve().parent
arq_csv = pasta / "consolidado_febre_amarela.csv" #alterar p/o caminho do arquivo

DB = {
    "host": os.getenv("DB_HOST", "localhost"),
    "port": int(os.getenv("DB_PORT", 3306)),
    "user": os.getenv("DB_USER", "root"),
    "password": os.getenv("DB_PASSWORD", "labinfo"),
    "database": os.getenv("DB_NAME", "vacinacao_datasus"),
    "charset": "utf8mb4",
}

TAMANHO_BLOCO = 50000


def limpar(df):
    df = df.copy()
    df["co_paciente"] = df["co_paciente"].astype("string").str.strip()
    df["tp_sexo_paciente"] = df["tp_sexo_paciente"].astype("string").str.strip().str.upper().str[:1]
    df["sg_uf_estabelecimento"] = df["sg_uf_estabelecimento"].astype("string").str.strip().str.upper().str[:2]
    df["co_vacina_grupo_atendimento"] = pd.to_numeric(df["co_vacina_grupo_atendimento"], errors="coerce")
    df["co_estrategia_vacinacao"] = pd.to_numeric(df["co_estrategia_vacinacao"], errors="coerce")
    df["dt_vacina"] = pd.to_datetime(df["dt_vacina"], errors="coerce").dt.date

    antes = len(df)
    df = df.dropna()
    df = df[df["co_paciente"] != ""]
    df["co_vacina_grupo_atendimento"] = df["co_vacina_grupo_atendimento"].astype(int)
    df["co_estrategia_vacinacao"] = df["co_estrategia_vacinacao"].astype(int)
    return df, antes - len(df)


def inserir_dimensoes(cur, df):
    cur.executemany(
        "INSERT IGNORE INTO sexo (tp_sexo_paciente) VALUES (%s)",
        [(v,) for v in df["tp_sexo_paciente"].unique()],
    )
    cur.executemany(
        "INSERT IGNORE INTO estado (sg_uf_estabelecimento) VALUES (%s)",
        [(v,) for v in df["sg_uf_estabelecimento"].unique()],
    )
    cur.executemany(
        "INSERT IGNORE INTO grupo (co_vacina_grupo_atendimento) VALUES (%s)",
        [(int(v),) for v in df["co_vacina_grupo_atendimento"].unique()],
    )
    cur.executemany(
        "INSERT IGNORE INTO estrategia (co_estrategia_vacinacao) VALUES (%s)",
        [(int(v),) for v in df["co_estrategia_vacinacao"].unique()],
    )


def inserir_fatos(cur, df, proximo_id):
    ids = range(proximo_id, proximo_id + len(df))
    linhas = list(zip(
        ids,
        df["co_paciente"],
        df["tp_sexo_paciente"],
        df["sg_uf_estabelecimento"],
        df["co_vacina_grupo_atendimento"],
        df["co_estrategia_vacinacao"],
        df["dt_vacina"],
    ))

    cur.executemany(
        "INSERT INTO vacinacao_febre_amarela (id, co_paciente, qtd_doses) VALUES (%s, %s, 1)",
        [(i, pac) for i, pac, *_ in linhas],
    )
    cur.executemany(
        "INSERT INTO doses_sexo_estado (vacinacao_id, tp_sexo_paciente, sg_uf_estabelecimento) "
        "VALUES (%s, %s, %s)",
        [(i, sx, uf) for i, _, sx, uf, *_ in linhas],
    )
    cur.executemany(
        "INSERT INTO doses_grupo_estrategia (vacinacao_id, co_vacina_grupo_atendimento, co_estrategia_vacinacao) "
        "VALUES (%s, %s, %s)",
        [(i, int(g), int(e)) for i, _, _, _, g, e, _ in linhas],
    )
    cur.executemany(
        "INSERT INTO doses_data (vacinacao_id, dt_vacina) VALUES (%s, %s)",
        [(i, dt) for i, *_, dt in linhas],
    )
    return proximo_id + len(df)


def main():
    if not arq_csv.exists():
        raise SystemExit(f"CSV não encontrado: {arq_csv}\nRode antes o filtros-vacinas.py")

    conn = pymysql.connect(**DB)
    total_lidos = total_inseridos = total_descartados = 0

    try:
        with conn.cursor() as cur:
            cur.execute("SELECT COALESCE(MAX(id), 0) + 1 FROM vacinacao_febre_amarela")
            proximo_id = cur.fetchone()[0]

        for bloco in pd.read_csv(arq_csv, chunksize=TAMANHO_BLOCO, dtype=str):
            total_lidos += len(bloco)
            bloco, descartados = limpar(bloco)
            total_descartados += descartados

            if bloco.empty:
                continue

            try:
                with conn.cursor() as cur:
                    inserir_dimensoes(cur, bloco)
                    proximo_id = inserir_fatos(cur, bloco, proximo_id)
                conn.commit()  # um commit por bloco
            except Exception:
                conn.rollback()
                raise

            total_inseridos += len(bloco)
            print(f"{total_inseridos} registros inseridos...", flush=True)
    finally:
        conn.close()

    print("\nConcluído.")
    print(f"  Linhas lidas do CSV : {total_lidos}")
    print(f"  Registros inseridos : {total_inseridos}")
    print(f"  Linhas descartadas  : {total_descartados} (valores vazios/inválidos)")


if __name__ == "__main__":
    main()
