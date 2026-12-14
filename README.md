# hermes-manim-education

Resolve questões de vestibular (Matemática e Física) e gera um **vídeo explicativo** com [Manim](https://www.manim.community/).
Um LLM local (Ollama) entende e resolve a questão, mas **quem confere a conta e desenha o vídeo é o código**:
o modelo nunca escreve código Manim e nenhuma resposta vira vídeo sem verificação.

![Exemplo de vídeo gerado](docs/img/demo.gif)

> Quadros de um vídeo gerado pelo projeto: [`docs/img/storyboard.png`](docs/img/storyboard.png).

## Teste em 1 minuto (sem modelo de linguagem)

As 5 demonstrações incluídas usam respostas gravadas, então rodam em qualquer máquina:

```bash
# com Docker (não instala nada além do Docker)
docker compose run --rm hme demo --only funcao-minimo      # vídeo em ./output/

# ou com Python 3.10+
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
hme doctor                       # confere Manim, ffmpeg e LaTeX
hme demo --only funcao-minimo    # ~15 s para renderizar
```

> Python local: o Manim precisa de `ffmpeg`, Cairo e Pango (`sudo apt install ffmpeg libcairo2-dev libpango1.0-dev pkg-config`).
> LaTeX é opcional (`texlive-latex-extra dvisvgm`): sem ele as fórmulas saem como texto Unicode.

## Resolver uma questão nova

1. Instale o [Ollama](https://ollama.com) e baixe um modelo: `ollama pull qwen3:8b`.
2. Escreva a questão (com alternativas) em um arquivo e rode:

```bash
hme solve -f questoes/exemplo.txt --answer C
# com Docker: docker compose run --rm hme solve -f /data/questoes/exemplo.txt --answer C
```

O vídeo e os artefatos ficam em `output/<id-da-questão>/`. `--answer` (gabarito) é opcional, mas é o que permite o
selo **"conferido com o gabarito oficial"**. Outros modelos/servidores: `HME_MODEL`, `HME_BASE_URL`, `HME_PROVIDER=openai`
(qualquer API compatível com OpenAI) — veja `hme solve --help`.

## Como funciona

```text
enunciado ─► intake ─► análise (LLM) ─► solução (LLM) ─► verificação ─► composição ─► Manim ─► vídeo
             código      JSON+schema     JSON+schema     SymPy          código        allowlist
```

| Etapa | Quem faz | Garantia |
|---|---|---|
| Intake | código | separa enunciado e alternativas A–E, normaliza o gabarito |
| Análise | LLM | JSON validado por schema; evidências são conferidas contra o enunciado (aviso se não aparecem) |
| Solução | LLM | passos + `check_expression` (uma conta que o código reavalia) |
| Verificação | **código (SymPy, sem `eval`)** | a conta tem que bater com a alternativa e com o gabarito; passos equivalentes |
| Composição | código | monta a `AnimationSpec` (um passo por vez, enunciado sempre visível) |
| Render | código | 13 tipos de elemento e 12 ações permitidos; auditoria de layout (fora da tela, sobreposição) |

Cada etapa com LLM roda em um laço **gerar → validar → corrigir**: se a saída for inválida (JSON quebrado, schema, conta errada),
os erros voltam ao modelo para nova tentativa (padrão: 3).

Status da resposta: `verified` (bate com o gabarito) · `consistent` (conta coerente, sem gabarito) · `needs_review` · `failed`.
Se não for `verified`/`consistent`, o comando **bloqueia** (código de saída 1) e explica o motivo; `--allow-unverified` força o vídeo, com aviso na tela.

## Comandos

| Comando | Para quê |
|---|---|
| `hme solve` | resolve uma questão e gera o vídeo (`--json` para agentes/scripts, `--no-render` só resolve) |
| `hme demo` / `hme list-demos` | demonstrações sem LLM |
| `hme render spec.json` | renderiza uma `AnimationSpec` pronta |
| `hme validate {input,analysis,draft,plan,spec} arq.json` | valida artefatos contra os schemas |
| `hme doctor` | diagnostica o ambiente |

Códigos de saída: `0` ok · `1` bloqueado (não verificado) · `2` uso/validação · `3` falha de render · `4` LLM indisponível.

## Usando com o Hermes Agent

O [`AGENTS.md`](AGENTS.md) da raiz ensina o Hermes a chamar `hme solve --json` e relatar o resultado real; há também a skill
`vestibular-video`:

```bash
scripts/install_hermes_skill.sh        # copia as skills para ~/.hermes/skills
```

Abra o Hermes **na raiz do repositório** (com o `.venv` ativo) e envie a questão. Modelos pequenos (8B) às vezes
descrevem em vez de executar; confira sempre se a saída mostra o comando rodando.

## Desenvolvimento

```bash
make install && make test      # 130+ testes; os de render rodam o Manim de verdade (~30 s)
make test-fast                 # sem render
```

- `src/hermes_education/` — `safe_math` (avaliação segura), `intake`, `llm/` (Ollama, OpenAI-compatível, replay),
  `pipeline/` (stages, verify, compose, runner), `renderer/` (spec, scene, layout, checks), `cli`.
- `src/hermes_education/data/schemas/` — contratos JSON (Draft 2020-12).
- `docs/` — conceitos pedagógicos, arquitetura e contratos de cada etapa.
- CI: [`.github/workflows/ci.yml`](.github/workflows/ci.yml).

## Limitações conhecidas

- **Qualidade real dos modelos locais não medida**: os testes usam um servidor de LLM simulado e respostas gravadas. Modelos de 8B
  podem errar a resolução; nesse caso a verificação bloqueia em vez de gerar um vídeo errado.
- A conferência automática cobre respostas de **um valor** numérico/simbólico; respostas com vários valores vão para `needs_review`.
- Figuras no enunciado ainda não são lidas (`visual_inputs` fica vazio). Gráficos/diagramas gerados: função, malha de área, reta numérica, barras, plano inclinado.
- Sem narração em áudio (v1).
- O vídeo padrão é 480p/15 fps (`--quality m|h` para mais).

## Licença

MIT. As questões de demonstração são originais deste projeto.
