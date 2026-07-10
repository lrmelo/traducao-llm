# Tradutor YML Ollama

Ferramenta em Python para traduzir arquivos `.yml` usando modelos locais do Ollama.

Ela foi pensada principalmente para arquivos de localização de jogos e mods, como arquivos no estilo Paradox/Crusader Kings III. O objetivo é traduzir o texto mantendo a estrutura técnica do `.yml`, como chaves, placeholders, tags e comandos do jogo.

## O que ele faz

- Traduz uma pasta ou um arquivo `.yml`.
- Mantém a mesma estrutura de pastas na saída.
- Mostra porcentagem de tradução, log e erros em uma interface gráfica.
- Reaproveita traduções existentes ao sincronizar uma tradução antiga com um original atualizado.
- Protege placeholders, comandos do jogo e referências internas de chaves dentro do texto, como `event_key.0001.desc:0`.
- Gera relatórios de debug quando o modelo retorna algo inválido ou suspeito.

## Requisitos

- Python 3.10 ou mais recente.
- Ollama instalado.
- Um modelo baixado no Ollama. O padrão do projeto é `qwen3:14b`. Recomendado usar um modelo semelhante ou melhor.

Para baixar um modelo:

```powershell
ollama pull qwen3:14b
```

Se o Ollama não estiver aberto, inicie:

```powershell
ollama serve
```

## Abrir a interface gráfica

Dentro da pasta do projeto execute

```powershell
py .\translate_yml_ollama_gui.py
```

Na interface você pode configurar:

- `Entrada`: pasta ou arquivo `.yml` original.
- `Saída`: pasta onde os arquivos traduzidos serão criados.
- `Debug`: pasta onde logs e respostas inválidas serão salvos.
- `Modelo`: modelo do Ollama que será usado.
- `Slot técnico`: nome técnico usado nas pastas, arquivos e cabeçalhos dos `.yml`. O padrão é `spanish`.
- `Glossário / guia de estilo`: arquivo `.txt` opcional com regras de tradução.

Importante: o texto é traduzido para **português brasileiro**. O valor `spanish` não significa tradução para espanhol; ele só indica que os arquivos serão gerados no slot espanhol do CK3/AGOT, por exemplo pasta `spanish`, arquivo `_l_spanish.yml` e cabeçalho `l_spanish:`.

## Traduzir pelo terminal (opcional)

Esta forma é apenas para quem prefere linha de comando ou quer automatizar alguma execução. Para uso normal, é melhor usar a interface gráfica, porque nela fica mais fácil acompanhar progresso, retries, erros e relatórios.

```powershell
cd C:\traducao-llm
py .\translate_yml_ollama_v3.py --input .\entrada --output .\saida --target-language spanish --model qwen3:14b --temperature 0 --max-chars 3000 --retries 5
```

## Trocar o modelo

Veja quais modelos existem na sua máquina:

```powershell
ollama list
```

Depois use o nome do modelo na interface ou no terminal:

```powershell
py .\translate_yml_ollama_v3.py --input .\entrada --output .\saida --model outro-modelo
```

## Parâmetros principais

- `model`: modelo do Ollama.
- `target-language`: slot técnico usado no nome da pasta, nome dos arquivos e cabeçalho dos `.yml`. O padrão é `spanish`. O texto continua sendo traduzido para português brasileiro.
- `temperature`: criatividade do modelo. Para tradução técnica, use `0`.
- `max-chars`: tamanho aproximado de cada lote enviado ao modelo. Se houver muitos erros, reduza.
- `retries`: quantas vezes tentar novamente quando um lote falhar.
- `num-ctx`: janela de contexto do modelo. Valores maiores permitem prompts/lotes maiores, mas podem usar mais memória e ficar mais lentos.

## Sincronizar tradução existente

Use a aba `Sincronizar` quando o original foi atualizado e você quer gerar uma nova tradução aproveitando a tradução antiga.

Você informa:

- `Original atualizado`: pasta atual do mod/jogo original.
- `Tradução existente`: pasta traduzida antiga.
- `Saída sincronizada`: nova pasta que será gerada.

O sincronizador:

- cria arquivos novos quando surgem no original;
- traduz entradas novas;
- reaproveita traduções antigas quando possível;
- remove da nova saída o que não existe mais no original;
- tenta lidar com arquivos movidos ou renomeados;
- salva um manifesto para detectar mudanças nas próximas sincronizações.

Importante: a sincronização gera uma nova pasta de saída. Ela não sobrescreve a tradução antiga.

## Reparar traduções antigas

Use a aba `Reparar` quando você já traduziu arquivos antes desta proteção de referências internas de chaves.

Ela compara:

- `Original usado na tradução`;
- `Tradução existente`;
- `Saída reparada`.

O reparo identifica linhas onde placeholders, comandos do jogo ou referências internas como `event_key.0001.desc:0` foram alterados na tradução antiga. Depois ele retraduz somente essas linhas com a IA usando as regras novas, preservando o restante da tradução.

Se a IA ainda falhar em uma linha isolada, o reparo tenta um ajuste mecânico como fallback e marca essa linha no relatório para revisão. O relatório fica na pasta `Debug`.

## Onde ver erros e relatórios

Por padrão, os arquivos ficam em `.ollama_debug`:

- `erros_gui.log`: erros registrados pela interface.
- `linhas_problematicas_ignoradas.txt`: linhas que falharam após todos os retries e foram mantidas no original. Quando houver uma resposta inválida útil para diagnóstico, a última resposta do modelo é anexada nesse relatório.
- `reparo_referencias_chaves.txt`: linhas retraduzidas ou marcadas para revisão pelo reparo.
- `suspeitos_nao_traduzidos_*.txt`: textos que podem ter voltado sem tradução.
- `arquivos_traduzidos_obsoletos.txt`: arquivos traduzidos que não existem mais no original atualizado.

## Observações

- A tradução automática ainda precisa de revisão humana.
- Por padrão, o projeto gera arquivos `l_spanish` com textos em português para funcionar junto de traduções PT-BR que usam o slot espanhol do CK3.
- A validação rígida de placeholders deve ficar ativada na maioria dos casos.
- As pastas `entrada`, `saida` e `.ollama_debug` são ignoradas pelo Git.
