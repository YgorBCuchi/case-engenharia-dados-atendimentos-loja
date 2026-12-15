# Consolidação de atendimentos em loja

Pipeline que lê arquivos de atendimento de loja em csv, xlsx e txt, padroniza os
campos, calcula tempo de espera e tempo de atendimento e grava uma base única em
csv. Essa base alimenta um dashboard em Power BI.

Projeto de portfólio, a partir de um exercício técnico de análise de dados.

## O problema

Cada atendimento registra até três momentos: check-in (o cliente chega e registra
a visita), início e fim do atendimento. A partir deles:

* Tempo de espera: início menos check-in
* Tempo de atendimento: fim menos início
* Atendido ou abandonado: campo `status`

A dificuldade está na origem. Os três arquivos vêm de extrações diferentes, e
nomes de coluna, formato de data, código de status e grafia de loja mudam em
cada um.

## Como rodar

```bash
pip install -r requirements.txt
python consolidar_atendimentos.py
```

O script lê os arquivos da pasta `data/`, grava `base_final.csv` ali e imprime um
relatório de conferência. Para usar outra pasta ou outro destino:

```bash
python consolidar_atendimentos.py --pasta ./data --saida ./data/base_final.csv
```

Não há caminho fixo no código. A pasta padrão é a `data/` que fica ao lado do
script (`Path(__file__).resolve().parent / "data"`), e não a do diretório de onde
o comando foi chamado, então o script roda de qualquer lugar. O arquivo de saída
é ignorado na leitura, pelo caminho e também pelo conteúdo, então rodar de novo
não duplica nada.

## Estrutura

```
.
├── README.md
├── .gitignore
├── consolidar_atendimentos.py       # pipeline de consolidação
├── requirements.txt
├── data/
│   ├── atendimentos_2025-10.csv     # origem, outubro
│   ├── atendimentos_2025-11.txt     # origem, novembro
│   ├── atendimentos_2025-12.xlsx    # origem, dezembro
│   └── base_final.csv               # saída consolidada
└── dashboard/
    └── dashboard_atendimentos.pbix  # dashboard Power BI
```

## Os dados de origem

Três extrações do mesmo processo, uma por mês, cada uma com um padrão próprio:

| | csv (out) | txt (nov) | xlsx (dez) |
|---|---|---|---|
| Linhas | 6.130 | 6.637 | 6.277 |
| Separador / encoding | `;`, UTF-8 BOM | tab, UTF-8 | |
| Data | `01/10/2025` | `20251108` | `2025-12-30T00:00:00` |
| Horários | segundos desde a meia-noite | `08/11/2025 09:03` | ISO-8601 |
| Status | `CONCL` / `DSTDO` | `concluido` / `abandonado` | `1` / `0` |
| Matrícula | `32430-8` | `142732.00` | `314620` |
| Loja | `Loja M. Tatuapé` | `Loja M Tatuape` | `Loja M. Tatuape` |

Nenhum dos três serve de padrão, então a conversão de tipo acontece em um único
lugar do código, por detecção de formato.

## Decisões técnicas

**Tudo é lido como texto (`dtype=str`).** A inferência de tipo do pandas muda
entre versões e entre arquivos: a mesma coluna vira `float` em um e `object` em
outro, e `astype(str)` produz `142732.0` em um lugar e `142732` em outro. Lendo
como texto e convertendo depois, em uma função só, o resultado não depende de
onde o script roda.

**O formato da data é detectado, não assumido.** `pd.to_datetime(dayfirst=True)`
aplicado a tudo inverte dia e mês nas datas ISO do xlsx: `2025-12-01` vira
`2025-01-12`, e só nos nove primeiros dias de cada mês. A função
`padronizar_datas` olha o conteúdo da coluna e escolhe o parser.

**O valor original do status é preservado** em `status_origem`, ao lado do
padronizado em `status`. Permite conferir o de-para no Power BI sem voltar ao
arquivo bruto.

**Nome de loja fora do de-para vira aviso.** Um de-para que cai no `else` cria
uma loja que não existe e ninguém percebe. O script normaliza o nome, consulta o
dicionário e imprime um aviso quando não encontra.

**A transformação é vetorizada** (`.str`, `.map`, `.loc`, aritmética de
`datetime`), sem loop linha a linha. O único `apply` é o da loja, onde a regra
fica mais legível como função nomeada.

**A saída usa `;`, `utf-8-sig` e vírgula decimal.** A vírgula não é estética:
com ponto, o Power BI e o Excel em pt-BR leem `17.91` como `1791`, e toda média
de tempo sai cerca de 60 vezes maior sem erro nenhum na tela. Para ler a base de
volta em Python: `pd.read_csv(..., sep=";", encoding="utf-8-sig", decimal=",")`.

## Inconsistências tratadas

### Status

Três codificações para os mesmos dois estados. O `0` do xlsx não tem rótulo na
origem, só o valor. Foi tratado como abandono por ser o complemento do `1` e ter
volume compatível com os `DSTDO` e `abandonado` dos outros arquivos.

| Origem | Padronizado | Volume |
|---|---|---|
| `concluido`, `CONCL`, `1` | `concluido` | 16.063 |
| `abandonado`, `DSTDO`, `0` | `abandonado` | 2.981 |

`desistido` e `abandonado` foram unificados. Para a métrica pedida, cliente que
saiu sem ser atendido, os dois significam a mesma coisa.

### Nome de loja

Quatro lojas, onze grafias. A normalização remove acentos, pontuação e
apóstrofos, baixa para minúsculo, colapsa espaços e resolve abreviações (`Lj`
para `loja`, `Sta` e `St.` para `santa`) antes de consultar o de-para.

| Grafias na origem | Padronizado |
|---|---|
| `Loja M. Tatuapé`, `Loja M Tatuape`, `Loja M. Tatuape` | `loja_tatuape` |
| `Loja Santa Cruz`, `Loja sta Cruz`, `Loja st. Cruz` | `loja_santa_cruz` |
| `Loja Dias D'avila`, `Lj Dias Davila`, `LOJA Dias Davila` | `loja_dias_davila` |
| `Loja Jaú`, `Lj jaú`, `Lj Ja` + caractere inválido | `loja_jau` |

A última linha merece nota: no txt o "ú" chegou corrompido, gravado como
caractere de substituição (U+FFFD). Nenhuma mudança de encoding na leitura
recupera o acento, então a limpeza remove o caractere e o de-para faz o resto.
Sem isso, as 786 linhas de Jaú de novembro viram uma quinta loja.

### Matrícula

Cada arquivo marca matrícula ausente de um jeito: `-` no csv (308 linhas), célula
vazia no txt (262) e `0` no xlsx (248). Os três viram nulo. `0` não é matrícula,
e deixá-lo passar cria um atendente com 818 atendimentos, o maior do ranking. O
formato também é unificado: `32430-8` e `142732.00` viram `324308` e `142732`.

São 818 linhas (4,3%) sem matrícula. Elas entram nas métricas de tempo e volume e
só ficam de fora da análise por atendente.

### Tempos negativos

Registro em que o fim antecede o início vira nulo, em vez de entrar negativo na
média. Na base atual não há nenhum, mas a trava fica no código porque esse é um
erro comum em sistema de senha.

## Dicionário da base final

| # | Coluna | Tipo | Descrição |
|---|---|---|---|
| 1 | `ano_do_mes` | int | Competência, AAAAMM |
| 2 | `data_atendimento` | date | Data do atendimento |
| 3 | `senha` | texto | Senha emitida no check-in |
| 4 | `checkin` | datetime | Chegada do cliente |
| 5 | `hrini` | datetime | Início do atendimento |
| 6 | `hrfim` | datetime | Fim do atendimento |
| 7 | `status` | texto | `concluido` ou `abandonado` |
| 8 | `matricula` | texto | Código do atendente, nulo quando ausente |
| 9 | `nome_loja` | texto | Loja padronizada |
| 10 | `tempo_espera(m)` | float | `hrini` menos `checkin`, em minutos |
| 11 | `tempo_atendimento(m)` | float | `hrfim` menos `hrini`, em minutos |
| 12 | `tipo_atendimento` | texto | `atendido` ou `abandonado` |
| 13 | `status_origem` | texto | Status como veio na extração |
| 14 | `arquivo_origem` | texto | Arquivo de onde a linha veio |

A ordem das 12 primeiras colunas é fixa. O conector de csv do Power Query grava o
número de colunas na consulta (`Columns=12` no `Csv.Document`), então coluna nova
inserida no meio empurra as últimas para fora da leitura e a atualização falha.
Colunas novas entram no fim. Para usar `status_origem` e `arquivo_origem` no
relatório, altere `Columns` para 14 no Power Query.

## Conferência

O script imprime, a cada execução:

* linhas lidas por arquivo contra linhas da base consolidada
* duplicatas por data, senha, loja e check-in
* de-para de status aplicado, com o volume de cada combinação
* nomes de loja que ficaram fora do de-para
* atendimentos por loja e mês
* nulos por coluna
* as métricas principais, para bater com os cartões do dashboard

## Resultados

| | |
|---|---|
| Registros | 19.044 |
| Período | out a dez/2025 |
| Lojas | 4 |
| Atendidos | 16.063 (84,35%) |
| Abandonos | 2.981 (15,65%) |
| Tempo médio de espera | 17,9 min |
| Tempo médio de atendimento | 28,8 min, só os atendidos |

O tempo médio de atendimento depende da régua: 28,8 min olhando só os atendidos e
25,8 min incluindo os abandonos, onde o registro fecha em cerca de um minuto. O
número que responde "quanto demora um atendimento" é o primeiro.

Por loja, a leitura fica mais interessante:

| Loja | Check-ins | Espera | Atendimento |
|---|---|---|---|
| `loja_santa_cruz` | 7.902 | 20,7 min | 24,4 min |
| `loja_tatuape` | 7.502 | 15,8 min | 26,8 min |
| `loja_jau` | 2.357 | 7,6 min | 31,8 min |
| `loja_dias_davila` | 1.283 | 32,1 min | 17,5 min |

E a taxa de abandono acompanha a espera: 8,5% até 5 minutos, 12,5% entre 5 e 10,
16,7% entre 10 e 30 e 27,6% acima de 30.

## Dashboard

`dashboard/dashboard_atendimentos.pbix`, com visão por loja e filtros de loja,
competência, data, status e matrícula. Cartões de total de check-ins, atendidos,
abandonos, percentual de atendidos e os dois tempos médios. Gráficos de volume
por loja e situação, tempos médios por loja, percentual de atendidos ao longo do
tempo, abandono por faixa de espera e variação em pontos percentuais por loja.

Para apontar a fonte de dados para a sua máquina: Transformar dados,
Configurações da fonte de dados, e indicar o caminho local de
`data/base_final.csv`.

## Limitações

* A granularidade é o atendimento, não o cliente. Sem identificador de cliente
  não dá para medir reincidência nem tempo total na loja de quem tirou mais de
  uma senha.
* O de-para de lojas é manual. Para quatro lojas funciona e é auditável. Para
  dezenas, o caminho é uma tabela de cadastro versionada, com o script apenas
  validando contra ela.
* Falta tratar virada de dia. Atendimento iniciado antes da meia-noite e
  encerrado depois apareceria como tempo negativo e seria anulado.
* Carga full a cada execução. Com 19 mil linhas roda em segundos. Crescendo, o
  passo seguinte é carga incremental por competência.
