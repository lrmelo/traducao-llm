# Tradutor de `.yml` com Ollama

Ferramenta em Python para traduzir arquivos de localização `.yml` usando um modelo local do Ollama.

Ela foi feita principalmente para jogos e mods, especialmente arquivos no estilo Paradox/Crusader Kings III. O script traduz os textos entre aspas e tenta preservar a estrutura técnica do arquivo, incluindo chaves, placeholders, variáveis, tags e comandos do jogo.

Exemplo de arquivo suportado:

```text
localization/english/culture/cultural_innovations_l_english.yml
```

O projeto tem dois modos de uso:

- `translate_yml_ollama_gui.py`: interface gráfica com progresso, log e aba de erros.
- `translate_yml_ollama_v3.py`: modo terminal.

## Uso rápido

1. Instale o [Ollama](https://ollama.com/).
2. Baixe um modelo, por exemplo:

```powershell
ollama pull qwen3:8b
```

3. Coloque seus arquivos `.yml` na pasta `entrada`.
4. Abra a interface gráfica:

```powershell
cd C:\traducao-llm
py .\translate_yml_ollama_gui.py
```

Na interface, selecione:

- `Entrada`: pasta ou arquivo `.yml` original.
- `Saída`: pasta onde os arquivos traduzidos serão salvos.
- `Modelo`: nome do modelo instalado no Ollama.
- `Max chars`, `Temperatura` e `Tentativas`: parâmetros da tradução.

## Sincronizar uma tradução existente

A interface gráfica também tem a aba `Sincronizar`.

Ela serve para comparar uma pasta original atualizada com uma pasta já traduzida e gerar uma nova saída sincronizada. Isso é útil quando o mod/jogo original recebeu atualização e a tradução precisa acompanhar.

Na aba `Sincronizar`, selecione:

- `Original atualizado`: pasta atual do mod/jogo em inglês ou outro idioma original.
- `Tradução existente`: pasta traduzida que será usada como base.
- `Saída sincronizada`: pasta onde a versão atualizada será gerada.

O sincronizador:

- cria arquivos traduzidos para arquivos novos;
- traduz entradas novas;
- traduz entradas alteradas quando existe histórico no manifesto;
- reaproveita traduções existentes quando a chave não mudou;
- reconstrói a estrutura de saída a partir da estrutura original atual;
- tenta reaproveitar traduções de arquivos que parecem ter sido movidos ou renomeados;
- gera relatório de arquivos traduzidos que não existem mais no original atual.

Depois de cada sincronização, ele salva um manifesto:

```text
.traducao_sync_manifest.json
```

Esse manifesto permite detectar, nas próximas execuções, quais linhas existentes mudaram no original e precisam ser traduzidas de novo.

Importante: na primeira sincronização de uma tradução antiga que ainda não tem manifesto, o script consegue identificar arquivos/linhas novas e reaproveitar traduções por chave, mas não tem como saber com certeza se uma linha antiga do original mudou antes do manifesto existir. A partir da primeira saída sincronizada, essa detecção passa a funcionar.

## Uso pelo terminal

```powershell
cd C:\traducao-llm
py .\translate_yml_ollama_v3.py --input .\entrada --output .\saida --model qwen3:8b --temperature 0 --max-chars 3000 --retries 5
```

Com glossário opcional:

```powershell
py .\translate_yml_ollama_v3.py --input .\entrada --output .\saida --model qwen3:8b --temperature 0 --max-chars 3000 --retries 5 --glossary .\glossario_exemplo.txt
```

## Como usar outro modelo

Se você já tiver outro modelo instalado no Ollama, troque o valor de `--model` ou altere o campo `Modelo` na interface gráfica.

Exemplos:

```powershell
ollama pull qwen3:4b
py .\translate_yml_ollama_v3.py --input .\entrada --output .\saida --model qwen3:4b
```

```powershell
ollama pull llama3.1:8b
py .\translate_yml_ollama_v3.py --input .\entrada --output .\saida --model llama3.1:8b
```

Para ver os modelos disponíveis na sua máquina:

```powershell
ollama list
```

## O que ele protege

Antes de enviar o texto para o modelo, o script mascara tokens técnicos como:

```text
[vassals|E]
[ROOT.Char.GetName]
$building_type_wind_furnace_01$
#P
#!
@prestige_icon!
\n
```

Depois da tradução, esses tokens são restaurados e validados. Se o modelo alterar, remover ou inventar algum marcador, a resposta é recusada e o lote é tentado novamente.

---

## Sumário

1. [O que o projeto faz](#1-o-que-o-projeto-faz)
2. [Para que serve](#2-para-que-serve)
3. [Principal diferença da versão v3](#3-principal-diferença-da-versão-v3)
4. [Como o projeto funciona internamente](#4-como-o-projeto-funciona-internamente)
5. [Requisitos](#5-requisitos)
6. [Estrutura recomendada de pastas](#6-estrutura-recomendada-de-pastas)
7. [Preparando o ambiente no Windows](#7-preparando-o-ambiente-no-windows)
8. [Preparando o Ollama](#8-preparando-o-ollama)
9. [Como usar](#9-como-usar)
10. [Comando recomendado inicial](#10-comando-recomendado-inicial)
11. [Argumentos disponíveis](#11-argumentos-disponíveis)
12. [Exemplos de saída](#12-exemplos-de-saída)
13. [O que o script traduz e o que ele não traduz](#13-o-que-o-script-traduz-e-o-que-ele-não-traduz)
14. [Proteção de placeholders e tags](#14-proteção-de-placeholders-e-tags)
15. [Como testar com segurança](#15-como-testar-com-segurança)
16. [Dicas úteis](#16-dicas-úteis)
17. [Problemas comuns e soluções](#17-problemas-comuns-e-soluções)
18. [Boas práticas para arquivos de localização](#18-boas-práticas-para-arquivos-de-localização)
19. [Explicação técnica para outra IA](#19-explicação-técnica-para-outra-ia)
20. [Pontos importantes para manutenção futura](#20-pontos-importantes-para-manutenção-futura)
21. [Limitações conhecidas](#21-limitações-conhecidas)
22. [Melhorias futuras sugeridas](#22-melhorias-futuras-sugeridas)
23. [Checklist rápido de uso](#23-checklist-rápido-de-uso)
24. [Resumo para outra IA](#24-resumo-para-outra-ia)

---

## 1. O que o projeto faz

O script `translate_yml_ollama_v3.py` lê um ou vários arquivos `.yml`, identifica textos humanos entre aspas, envia esses textos em lotes para um modelo local no Ollama e salva uma nova versão traduzida em uma pasta de saída.

Exemplo de entrada:

```yaml
l_english:
 innovation_motte:0 "Mottes"
 innovation_motte_desc:0 "The motte is a simple yet effective fortification, allowing us to protect our settlements."
 unlock_wind_furnaces:0 "Unlocks the $building_type_wind_furnace_01$ line of [buildings|E] in coastal [holdings|E]."
```

Exemplo de saída:

```yaml
l_braz_por:
 innovation_motte:0 "Motas"
 innovation_motte_desc:0 "A mota é uma fortificação simples, porém eficaz, que nos permite proteger nossos assentamentos."
 unlock_wind_furnaces:0 "Desbloqueia a linha $building_type_wind_furnace_01$ de [buildings|E] em [holdings|E] costeiros."
```

O script preserva:

- nomes das chaves, como `innovation_motte_desc`;
- sufixos de localização, como `:0`, `:1`, `:2` etc.;
- estrutura geral do arquivo `.yml`;
- comentários;
- quebras de linha do arquivo;
- codificação UTF-8 com ou sem BOM;
- variáveis e placeholders, como `[ROOT.Char.GetName]`, `[Character.GetSheHe]`, `$variable$`;
- tags de formatação, como `#bold`, `#weak`, `#italic`, `#!`;
- ícones, como `@prestige_icon!`;
- sequências literais como `\n`, `\r` e `\t`;
- cabeçalho de idioma, convertendo, por exemplo, `l_english:` ou `l_spanish:` para `l_braz_por:`;
- nome do arquivo de saída, convertendo, por exemplo, `_l_english.yml` para `_l_braz_por.yml`.

---

## 2. Para que serve

Este projeto serve para acelerar a tradução de grandes volumes de arquivos de localização, especialmente quando existem muitos arquivos `.yml` com centenas ou milhares de linhas.

Casos de uso comuns:

- traduzir mods de jogos para português do Brasil;
- traduzir arquivos de localização de Crusader Kings III, Europa Universalis, Hearts of Iron, Stellaris e outros jogos com formato semelhante;
- traduzir arquivos `.yml` mantendo chaves técnicas intactas;
- evitar que uma IA altere acidentalmente variáveis, tags e placeholders;
- automatizar tradução em lotes com um modelo local;
- trabalhar offline, usando Ollama e um LLM instalado na própria máquina;
- criar uma base inicial de tradução para depois revisar manualmente.

Este projeto não substitui completamente revisão humana. Ele acelera o trabalho pesado, mas a revisão ainda é recomendada para termos técnicos, estilo, gênero gramatical, contexto narrativo e consistência terminológica.

---

## 3. Principal diferença da versão v3

A versão anterior dependia principalmente do prompt para convencer o modelo a preservar tags como:

```text
[vassals|E]
[buildings|E]
$building_type_wind_furnace_01$
#bold
#!
```

Isso não é seguro o suficiente. Em testes, o modelo podia transformar:

```yaml
same_culture_group_reduced_factionalism:1 "[vassals|E] whose [culture|E] has a shared [heritage|E] with yours are less likely to join [independence_factions|E]"
```

em algo como:

```yaml
same_culture_group_reduced_factionalism:1 "Vassalos cuja [culture|E] possui uma [heritage|E] compartilhada com a sua são menos propensos a se juntar a [independence_factions|E]"
```

O problema nesse exemplo é que `[vassals|E]` foi perdido. Para o jogo, isso pode remover tooltip, link, formatação ou referência interna.

A versão `v3` corrige isso com três camadas de proteção:

1. **Máscara antes da tradução**  
   Antes de enviar o texto ao modelo, o script troca tokens técnicos por marcadores temporários:

   ```text
   [vassals|E] whose [culture|E] has a shared [heritage|E]
   ```

   vira:

   ```text
   §KEEP000§ whose §KEEP001§ has a shared §KEEP002§
   ```

2. **Tradução apenas do texto humano**  
   O modelo recebe marcadores simples e é instruído a copiá-los exatamente:

   ```text
   §KEEP000§ cuja §KEEP001§ compartilha uma §KEEP002§
   ```

3. **Restauração e validação rígida**  
   Depois da resposta, o script restaura os tokens originais:

   ```text
   [vassals|E] cuja [culture|E] compartilha uma [heritage|E]
   ```

   Em seguida, compara os tokens do original e da tradução. Se faltar, sobrar ou mudar algum token, o lote falha e é tentado novamente. Se continuar falhando, o processo é interrompido para evitar salvar um arquivo quebrado.

---

## 4. Como o projeto funciona internamente

Fluxo resumido:

1. Recebe uma pasta ou arquivo `.yml` via argumento `--input`.
2. Procura arquivos `.yml` dentro da pasta, se a entrada for uma pasta.
3. Lê cada arquivo preservando UTF-8 com ou sem BOM.
4. Identifica linhas traduzíveis com valores entre aspas.
5. Extrai apenas o texto humano dentro das aspas.
6. Procura tokens técnicos dentro do texto extraído.
7. Substitui tokens técnicos por marcadores temporários, como `§KEEP000§`.
8. Divide os textos em lotes menores usando `--max-chars`.
9. Envia cada lote para o Ollama pelo endpoint local:

```text
http://localhost:11434/api/chat
```

10. Usa `think: false` e `/no_think` para reduzir respostas com raciocínio ou explicações.
11. Usa `format` com schema JSON para pedir saída estruturada.
12. Valida se a resposta contém a mesma quantidade de itens e os mesmos IDs.
13. Restaura os tokens originais no lugar dos marcadores `§KEEP000§`.
14. Valida se os tokens protegidos do original e da tradução são exatamente equivalentes.
15. Substitui os textos originais pelas traduções.
16. Ajusta o cabeçalho de idioma, por exemplo de `l_english:` para `l_braz_por:`.
17. Ajusta o nome do arquivo de saída, por exemplo de `_l_english.yml` para `_l_braz_por.yml`.
18. Salva o resultado na pasta definida em `--output`.

---

## 5. Requisitos

### 5.1. Sistema operacional

O projeto foi pensado para Windows, mas também pode funcionar em Linux e macOS com pequenos ajustes nos comandos de terminal.

### 5.2. Programas necessários

Você precisa ter instalado:

- Python 3.10 ou superior;
- Ollama;
- um modelo local baixado no Ollama, como `qwen3:8b`.

O script usa apenas bibliotecas padrão do Python, como `argparse`, `json`, `re`, `urllib.request`, `pathlib` e `collections`. Não é necessário instalar pacotes com `pip` para o funcionamento básico.

### 5.3. Modelo recomendado

Para uma máquina com 16 GB de RAM e GPU como RX 7600:

```text
qwen3:8b
```

Para máquina mais fraca:

```text
qwen3:4b
```

Para máquina mais forte, como 32 GB de RAM e GPU com 16 GB de VRAM:

```text
qwen3:14b
```

Para tradução em massa, comece sempre com temperatura baixa:

```text
--temperature 0
```

---

## 6. Estrutura recomendada de pastas

Crie uma pasta principal para o projeto:

```text
C:\traducao-llm\
```

Estrutura recomendada:

```text
C:\traducao-llm\
│
├── entrada\
│   └── english\
│       └── culture\
│           └── cultural_innovations_l_english.yml
│
├── saida\
│
├── .ollama_debug\
│
├── translate_yml_ollama_v3.py
│
└── README.md
```

Também é possível usar arquivos diretamente dentro de `entrada`:

```text
C:\traducao-llm\
│
├── entrada\
│   └── cultural_innovations_l_spanish.yml
│
├── saida\
│
└── translate_yml_ollama_v3.py
```

A pasta `.ollama_debug` é criada para salvar respostas inválidas do modelo caso o JSON venha quebrado ou fora do formato esperado.

---

## 7. Preparando o ambiente no Windows

Abra o PowerShell.

Crie a pasta do projeto:

```powershell
mkdir C:\traducao-llm
cd C:\traducao-llm
```

Crie as pastas de entrada e saída:

```powershell
mkdir entrada
mkdir saida
```

Coloque o script dentro da pasta:

```text
C:\traducao-llm\translate_yml_ollama_v3.py
```

Coloque seus arquivos `.yml` dentro de:

```text
C:\traducao-llm\entrada\
```

Exemplo:

```text
C:\traducao-llm\entrada\cultural_innovations_l_spanish.yml
```

ou:

```text
C:\traducao-llm\entrada\english\culture\cultural_innovations_l_english.yml
```

---

## 8. Preparando o Ollama

Baixe o modelo desejado:

```powershell
ollama pull qwen3:8b
```

Confira se o modelo foi instalado:

```powershell
ollama list
```

Se o servidor do Ollama não estiver ativo, rode:

```powershell
ollama serve
```

Deixe essa janela aberta enquanto executa o script em outro PowerShell.

---

## 9. Como usar

### 9.1. Traduzir uma pasta inteira

Dentro de `C:\traducao-llm`, execute:

```powershell
py .\translate_yml_ollama_v3.py --input .\entrada --output .\saida --model qwen3:8b
```

Se `py` não funcionar, use:

```powershell
python .\translate_yml_ollama_v3.py --input .\entrada --output .\saida --model qwen3:8b
```

---

### 9.2. Traduzir apenas um arquivo

```powershell
py .\translate_yml_ollama_v3.py --input .\entrada\cultural_innovations_l_spanish.yml --output .\saida --model qwen3:8b
```

---

### 9.3. Usar lotes menores

Se o modelo quebrar a resposta JSON, travar, demorar demais ou perder marcador protegido, reduza o tamanho dos lotes:

```powershell
py .\translate_yml_ollama_v3.py --input .\entrada --output .\saida --model qwen3:8b --max-chars 3000
```

Se ainda falhar:

```powershell
py .\translate_yml_ollama_v3.py --input .\entrada --output .\saida --model qwen3:8b --max-chars 1500
```

Para arquivos muito sensíveis:

```powershell
py .\translate_yml_ollama_v3.py --input .\entrada --output .\saida --model qwen3:8b --max-chars 1000 --retries 8
```

---

### 9.4. Usar temperatura zero

Para traduções mais estáveis e menos criativas:

```powershell
py .\translate_yml_ollama_v3.py --input .\entrada --output .\saida --model qwen3:8b --temperature 0
```

---

### 9.5. Usar outro modelo

Para usar `qwen3:4b`:

```powershell
ollama pull qwen3:4b
py .\translate_yml_ollama_v3.py --input .\entrada --output .\saida --model qwen3:4b
```

Para usar `qwen3:14b`:

```powershell
ollama pull qwen3:14b
py .\translate_yml_ollama_v3.py --input .\entrada --output .\saida --model qwen3:14b
```

---

### 9.6. Desativar validação rígida de placeholders

Não recomendado, mas existe para casos extremos:

```powershell
py .\translate_yml_ollama_v3.py --input .\entrada --output .\saida --model qwen3:8b --no-strict-placeholders
```

Use isso apenas se você tiver certeza de que o erro é falso positivo ou se quiser gerar uma saída inicial mesmo com risco de placeholders alterados.

Por padrão, a validação rígida fica ativada.

---

## 10. Comando recomendado inicial

Para o primeiro uso, recomenda-se:

```powershell
py .\translate_yml_ollama_v3.py --input .\entrada --output .\saida --model qwen3:8b --temperature 0 --max-chars 3000 --num-ctx 32768 --retries 5
```

Esse comando é conservador e reduz a chance de:

- JSON inválido;
- resposta cortada;
- perda de marcador `§KEEP000§`;
- alteração de placeholder;
- comentários indesejados do modelo.

Depois, se tudo estiver funcionando bem, você pode tentar aumentar os lotes:

```powershell
py .\translate_yml_ollama_v3.py --input .\entrada --output .\saida --model qwen3:8b --temperature 0 --max-chars 5000 --num-ctx 32768 --retries 5
```

---

## 11. Argumentos disponíveis

O script aceita os seguintes argumentos:

| Argumento | Obrigatório | Padrão | Descrição |
|---|---:|---|---|
| `--input` | Sim | Nenhum | Pasta ou arquivo `.yml` de entrada. |
| `--output` | Sim | Nenhum | Pasta onde os arquivos traduzidos serão salvos. |
| `--model` | Não | `qwen3:8b` | Modelo do Ollama usado na tradução. |
| `--target-language` | Não | `braz_por` | Código de idioma usado no cabeçalho e no nome dos arquivos. |
| `--max-chars` | Não | `4000` | Tamanho aproximado de cada lote enviado ao modelo. |
| `--temperature` | Não | `0.0` | Criatividade do modelo. Para tradução, use `0` a `0.2`. |
| `--num-ctx` | Não | `32768` | Janela de contexto enviada ao Ollama. |
| `--retries` | Não | `5` | Número de tentativas por lote em caso de erro. |
| `--debug-dir` | Não | `.ollama_debug` | Pasta onde respostas inválidas do modelo serão salvas. |
| `--glossary` | Não | vazio | Arquivo `.txt` opcional com glossário e guia de estilo. |
| `--no-strict-placeholders` | Não | desativado | Desativa a validação rígida de placeholders. Não recomendado. |

---

## 12. Exemplos de saída

### 12.1. Entrada com pasta de idioma

Entrada:

```text
C:\traducao-llm\entrada\english\culture\cultural_innovations_l_english.yml
```

Saída:

```text
C:\traducao-llm\saida\braz_por\culture\cultural_innovations_l_braz_por.yml
```

### 12.2. Entrada com arquivo direto

Entrada:

```text
C:\traducao-llm\entrada\cultural_innovations_l_spanish.yml
```

Saída:

```text
C:\traducao-llm\saida\cultural_innovations_l_braz_por.yml
```

### 12.3. Entrada em pasta `spanish`

Entrada:

```text
C:\traducao-llm\entrada\spanish\culture\cultural_innovations_l_spanish.yml
```

Saída:

```text
C:\traducao-llm\saida\braz_por\culture\cultural_innovations_l_braz_por.yml
```

---

## 13. O que o script traduz e o que ele não traduz

### 13.1. Traduz

O script traduz textos entre aspas depois de `:`.

Exemplo:

```yaml
my_key:0 "The king has arrived."
```

Texto traduzido:

```yaml
my_key:0 "O rei chegou."
```

---

### 13.2. Não traduz

O script não traduz chaves:

```yaml
my_key:0
```

O script não traduz comentários:

```yaml
# This is a comment
```

O script não traduz cabeçalhos de forma livre. Ele apenas troca cabeçalhos de localização conhecidos no começo do arquivo, como:

```yaml
l_english:
```

para:

```yaml
l_braz_por:
```

O script não traduz variáveis e placeholders. Na versão `v3`, eles são mascarados antes da tradução.

Exemplos:

```text
[ROOT.Char.GetName]
[Character.GetSheHe]
[recipient.GetFirstName]
[culture|E]
[vassals|E]
$VALUE$
$building_type_wind_furnace_01$
#bold
#weak
#!
@prestige_icon!
\n
\n\n
{VALUE}
```

---

## 14. Proteção de placeholders e tags

A proteção de placeholders é a parte mais importante da versão `v3`.

O script usa uma expressão regular chamada `PROTECTED_TOKEN_RE` para encontrar tokens que não devem ser traduzidos.

Ela cobre os padrões mais comuns:

```text
[qualquer_coisa]
$variavel$
@icone!
#bold
#weak
#P
#!
\n
\r
\t
{0}
{VALUE}
```

Exemplo real:

```yaml
unlock_wind_furnaces:0 "Unlocks the $building_type_wind_furnace_01$ line of [buildings|E] in coastal [holdings|E] in [GetGeographicalRegion('world_india').GetName]"
```

Antes de enviar ao modelo, vira algo parecido com:

```text
Unlocks the §KEEP000§ line of §KEEP001§ in coastal §KEEP002§ in §KEEP003§
```

O modelo traduz:

```text
Desbloqueia a linha §KEEP000§ de §KEEP001§ em §KEEP002§ costeiros em §KEEP003§
```

Depois o script restaura:

```yaml
unlock_wind_furnaces:0 "Desbloqueia a linha $building_type_wind_furnace_01$ de [buildings|E] em [holdings|E] costeiros em [GetGeographicalRegion('world_india').GetName]"
```

Se o modelo remover ou alterar qualquer marcador, por exemplo `§KEEP001§`, o lote falha e é reenviado. Se continuar falhando após o número de tentativas definido em `--retries`, o processo é interrompido.

Mensagem típica:

```text
Marcadores protegidos ausentes na resposta: ['§KEEP001§']
```

ou:

```text
Tokens protegidos alterados. Faltando: {'[buildings|E]': 1} | Extras: {}
```

Isso é intencional. É melhor interromper a tradução do que salvar um arquivo com tags quebradas.

---

## 15. Como testar com segurança

Antes de traduzir muitos arquivos, faça um teste com apenas um arquivo pequeno.

Crie uma pasta de teste:

```powershell
mkdir .\teste
copy .\entrada\cultural_innovations_l_spanish.yml .\teste\
```

Rode:

```powershell
py .\translate_yml_ollama_v3.py --input .\teste --output .\saida_teste --model qwen3:8b --temperature 0 --max-chars 3000 --retries 5
```

Depois abra o arquivo gerado em:

```text
C:\traducao-llm\saida_teste\
```

Confira principalmente:

- se o cabeçalho virou `l_braz_por:`;
- se as chaves continuam iguais;
- se os placeholders foram preservados;
- se não há comentários extras do modelo;
- se as aspas não quebraram;
- se o português está natural;
- se o arquivo abre normalmente no editor;
- se o jogo/mod não acusa erro de localização.

---

## 16. Dicas úteis

### 16.1. Use lotes menores se houver erro

LLMs às vezes geram JSON inválido ou perdem marcadores quando recebem lotes grandes.

Se aparecer erro como:

```text
Unterminated string starting at...
```

ou:

```text
A resposta não contém JSON válido com items.
```

ou:

```text
Marcadores protegidos ausentes na resposta...
```

reduza `--max-chars`:

```powershell
py .\translate_yml_ollama_v3.py --input .\entrada --output .\saida --model qwen3:8b --max-chars 1500
```

Se continuar:

```powershell
py .\translate_yml_ollama_v3.py --input .\entrada --output .\saida --model qwen3:8b --max-chars 1000 --retries 8
```

---

### 16.2. Use temperatura baixa

Para tradução, prefira:

```powershell
--temperature 0
```

ou no máximo:

```powershell
--temperature 0.1
```

Temperatura alta aumenta o risco de:

- paráfrases exageradas;
- comentários indesejados;
- mudança de placeholders;
- JSON inválido;
- perda de marcadores `§KEEP000§`.

---

### 16.3. Verifique a pasta `.ollama_debug`

Quando o modelo devolve uma resposta inválida, o script salva a resposta em:

```text
C:\traducao-llm\.ollama_debug\
```

Abra o arquivo salvo para entender o problema.

Geralmente será uma destas situações:

- o modelo respondeu com explicação;
- o modelo colocou markdown;
- o modelo quebrou o JSON;
- o modelo cortou a resposta;
- o modelo mudou IDs;
- o modelo perdeu algum item;
- o modelo removeu algum marcador `§KEEP000§`.

---

### 16.4. Não use lotes enormes

Mesmo que o modelo suporte contexto grande, tradução em massa funciona melhor em lotes menores.

Valores recomendados:

```text
1000  -> muito seguro, mais lento
1500  -> seguro
3000  -> bom equilíbrio
4000  -> padrão da v3
5000  -> mais rápido, mas pode falhar mais
10000 -> não recomendado para arquivos sensíveis
```

---

### 16.5. Revise arquivos críticos manualmente

O script automatiza a tradução, mas não garante perfeição linguística.

Atenção especial para:

- gênero gramatical;
- contexto medieval/fantasia;
- nomes próprios;
- termos técnicos do jogo;
- consistência entre arquivos diferentes;
- tom narrativo;
- textos já traduzidos no arquivo original.

---

### 16.6. Mantenha backup dos originais

Nunca rode a tradução diretamente sobre a pasta original do mod sem backup.

Fluxo recomendado:

```text
mod_original\
mod_traduzido\
traducao-llm\entrada\
traducao-llm\saida\
```

Copie arquivos originais para `entrada`, rode o script, revise `saida`, e só depois copie para o mod traduzido.

---

### 16.7. Use a v3 no lugar da v2

A versão `v2` melhorou o JSON estruturado, mas ainda dependia mais do modelo para preservar placeholders. A versão `v3` é mais segura porque mascara os tokens antes da tradução.

Use:

```powershell
py .\translate_yml_ollama_v3.py --input .\entrada --output .\saida --model qwen3:8b
```

Evite usar `v2` para arquivos com muitos placeholders.

---

## 17. Problemas comuns e soluções

### 17.1. Erro: `Entrada não encontrada`

Causa: o caminho informado em `--input` está errado.

Solução:

```powershell
cd C:\traducao-llm
dir
```

Confira se a pasta `entrada` existe.

Rode novamente:

```powershell
py .\translate_yml_ollama_v3.py --input .\entrada --output .\saida --model qwen3:8b
```

---

### 17.2. Erro: `Nenhum arquivo .yml encontrado`

Causa: a pasta de entrada não tem arquivos `.yml`.

Solução: coloque os arquivos dentro de `entrada` ou informe o caminho correto.

---

### 17.3. Erro: `Connection refused` ou falha ao conectar no Ollama

Causa: o servidor do Ollama não está rodando.

Solução:

```powershell
ollama serve
```

Depois rode o script em outra janela do PowerShell.

---

### 17.4. Erro: JSON inválido

Causa: o modelo respondeu fora do formato esperado.

Soluções:

Use lotes menores:

```powershell
--max-chars 1500
```

Use temperatura zero:

```powershell
--temperature 0
```

Aumente as tentativas:

```powershell
--retries 8
```

Tente outro modelo:

```powershell
--model qwen3:4b
```

ou:

```powershell
--model qwen3:14b
```

---

### 17.5. Erro: marcadores protegidos ausentes

Causa: o modelo removeu ou alterou `§KEEP000§`, `§KEEP001§` ou outro marcador temporário.

Isso significa que o script impediu que o arquivo fosse salvo com placeholders quebrados.

Soluções:

```powershell
py .\translate_yml_ollama_v3.py --input .\entrada --output .\saida --model qwen3:8b --max-chars 1500 --temperature 0 --retries 8
```

Se continuar, tente um modelo diferente:

```powershell
ollama pull qwen3:14b
py .\translate_yml_ollama_v3.py --input .\entrada --output .\saida --model qwen3:14b --max-chars 1500 --temperature 0 --retries 8
```

---

### 17.6. O modelo está traduzindo placeholders

Na versão `v3`, isso deve ser bloqueado pela máscara e pela validação rígida.

Se ainda acontecer, provavelmente o placeholder usa um padrão novo que não está coberto por `PROTECTED_TOKEN_RE`.

Soluções:

- adicione o novo padrão à expressão regular `PROTECTED_TOKEN_RE`;
- rode novamente;
- mantenha `--temperature 0`;
- use lotes menores;
- evite `--no-strict-placeholders`.

---

### 17.7. A tradução ficou literal demais

Causa: temperatura muito baixa e/ou modelo pequeno.

Soluções:

- testar `qwen3:14b` em máquina mais forte;
- usar `--temperature 0.1`;
- adicionar glossário no prompt dentro de `call_ollama(...)`;
- revisar manualmente trechos narrativos.

---

### 17.8. O arquivo original já está parcialmente traduzido

Causa: alguns arquivos têm nome `spanish`, `english` ou outro idioma, mas o conteúdo pode estar misturado ou já traduzido.

Solução: revise uma amostra antes. O script não detecta automaticamente se uma linha já está em português. Ele tenta traduzir tudo que estiver entre aspas.

---

## 18. Boas práticas para arquivos de localização

### 18.1. Preserve o formato original

Arquivos `.yml` de localização podem ser sensíveis a formatação.

Evite alterar manualmente sem necessidade:

- indentação;
- chaves;
- nomes de arquivo;
- cabeçalho `l_...:`;
- aspas;
- codificação;
- tags especiais.

---

### 18.2. Use nomes corretos para idioma

Para português brasileiro em jogos da Paradox, geralmente se usa:

```text
braz_por
```

Por isso o script usa por padrão:

```yaml
l_braz_por:
```

E arquivos como:

```text
arquivo_l_braz_por.yml
```

---

### 18.3. Faça validação posterior

Depois da tradução, é útil procurar possíveis problemas.

Comando para encontrar arquivos gerados:

```powershell
dir .\saida -Recurse -Filter *.yml
```

Comando para procurar placeholders comuns:

```powershell
Select-String -Path .\saida\*.yml -Pattern "\[|\$|#" -Recurse
```

Comando para procurar possíveis comentários indevidos do modelo:

```powershell
Select-String -Path .\saida\*.yml -Pattern "Aqui está|Tradução|Segue|JSON|comentário" -Recurse
```

Comando para procurar marcadores temporários que não deveriam ter sobrado:

```powershell
Select-String -Path .\saida\*.yml -Pattern "§KEEP" -Recurse
```

Se esse último comando encontrar algo, houve erro e o arquivo precisa ser revisado.

---

## 19. Explicação técnica para outra IA

Este projeto não usa uma biblioteca YAML completa para reescrever o arquivo. Ele trabalha em nível de texto para preservar o máximo possível da formatação original.

A função principal de detecção é:

```python
find_value_span(line)
```

Ela procura:

1. uma linha que não seja comentário;
2. a primeira ocorrência de `:`;
3. a primeira aspa `"` depois dos dois-pontos;
4. a aspa final correspondente, considerando aspas escapadas.

Isso permite extrair apenas o valor traduzível.

Exemplo:

```yaml
some_key:0 "Human text with [ROOT.Char.GetName] and $gold$"
```

A função extrai:

```text
Human text with [ROOT.Char.GetName] and $gold$
```

A chave `some_key:0` não é enviada como texto a ser traduzido. Ela permanece intacta no arquivo original.

Na versão `v3`, antes de montar o lote para o modelo, o script chama:

```python
protect_text(text)
```

Essa função usa `PROTECTED_TOKEN_RE` para substituir tokens técnicos por marcadores temporários:

```text
[ROOT.Char.GetName] -> §KEEP000§
$gold$              -> §KEEP001§
```

Depois, os textos extraídos são transformados em objetos JSON:

```json
{
  "items": [
    {"id": "0", "text": "Human text with §KEEP000§ and §KEEP001§"},
    {"id": "1", "text": "Another text"}
  ]
}
```

O modelo deve responder no mesmo formato:

```json
{
  "items": [
    {"id": "0", "text": "Texto humano com §KEEP000§ e §KEEP001§"},
    {"id": "1", "text": "Outro texto"}
  ]
}
```

A função:

```python
unprotect_text(masked_translation, tokens)
```

restaura os tokens originais.

Em seguida, a função:

```python
validate_protected_tokens(original_text, translated_text)
```

compara a lista de tokens protegidos do texto original com a lista de tokens protegidos do texto traduzido, usando `Counter`. Isso garante que o conjunto e a quantidade de tokens sejam iguais.

A validação exige:

- mesma quantidade de itens;
- mesmos IDs;
- JSON válido;
- campo `items` presente;
- todos os marcadores `§KEEP000§` restaurados;
- nenhum marcador `§KEEP...§` sobrando;
- mesmos tokens protegidos antes e depois da tradução.

Se a resposta for inválida, o script tenta novamente até o limite definido por `--retries`.

Se ainda falhar, o processo é interrompido para evitar gerar arquivo incompleto ou com placeholders quebrados.

---

## 20. Pontos importantes para manutenção futura

### 20.1. Onde mudar o prompt

O prompt está dentro da função:

```python
call_ollama(...)
```

Mais especificamente nas variáveis:

```python
system_prompt
user_prompt
```

Se o modelo estiver errando termos, é possível adicionar regras no prompt.

Exemplo:

```text
- Traduza "realm" como "reino" quando se referir ao domínio político.
- Traduza "liege" como "suserano".
- Traduza "vassal" como "vassalo".
```

---

### 20.2. Onde mudar os padrões protegidos

Os tokens protegidos são definidos em:

```python
PROTECTED_TOKEN_RE
```

Se aparecer um placeholder novo que o script não protege, adicione um novo padrão nesse regex.

Exemplos de padrões já cobertos:

```text
[culture|E]
[ROOT.Char.GetName]
[GetGeographicalRegion('world_india').GetName]
$variable$
#bold
#weak
#!
@icon!
\n
{VALUE}
```

---

### 20.3. Onde mudar o tamanho dos lotes

O lote é controlado por:

```text
--max-chars
```

Internamente, a função responsável é:

```python
make_chunks(entries, max_chars)
```

Na `v3`, o valor padrão é:

```text
4000
```

---

### 20.4. Onde mudar o idioma de saída

Use:

```powershell
--target-language braz_por
```

Internamente, isso afeta:

- o cabeçalho `l_braz_por:`;
- o nome do arquivo `_l_braz_por.yml`;
- diretórios conhecidos como `english`, `spanish`, `french`, `german`, `russian`, `simp_chinese`, `korean` e `braz_por`.

---

### 20.5. Onde salvar respostas inválidas

Use:

```powershell
--debug-dir .ollama_debug
```

Internamente, isso é tratado por:

```python
save_debug_response(debug_dir, content)
```

---

### 20.6. Como o script evita arquivos incompletos

O script só escreve o arquivo final depois de processar todos os lotes do arquivo atual.

Se um lote falhar, o script interrompe o processo e não salva uma versão parcial daquele arquivo. Isso reduz o risco de misturar trechos originais e traduzidos sem perceber.

---

## 21. Limitações conhecidas

Este script não é perfeito. Algumas limitações:

1. Ele só traduz valores entre aspas.
2. Ele não entende semanticamente todo o arquivo YAML.
3. Ele depende do modelo obedecer ao formato JSON.
4. Ele pode falhar se uma linha tiver formato muito diferente do esperado.
5. Ele pode traduzir texto que já está em português se o arquivo tiver conteúdo misto.
6. Ele não cria glossário automático.
7. Ele não compara tradução com versão anterior.
8. Ele não valida sintaxe YAML completa depois da tradução.
9. Ele não garante consistência terminológica perfeita em milhares de linhas.
10. Ele protege apenas os padrões definidos em `PROTECTED_TOKEN_RE`.
11. Se um jogo/mod usar um placeholder com formato diferente, talvez seja necessário adicionar esse padrão ao regex.
12. Ele não traduz textos fora de aspas.
13. Ele não faz retomada automática no meio de um arquivo que falhou.

---

## 22. Melhorias futuras sugeridas

Uma IA ou desenvolvedor que continue este projeto pode implementar:

- modo de glossário fixo;
- validação YAML real depois da tradução;
- relatório de comparação entre original e traduzido;
- relatório de alterações suspeitas;
- detecção de texto já traduzido;
- retomada automática a partir do último lote concluído;
- cache de traduções repetidas;
- interface gráfica simples;
- suporte a múltiplos idiomas de saída;
- pós-processamento para termos de Crusader Kings III;
- modo de revisão em que o modelo melhora uma tradução existente;
- suporte a arquivos `.csv`, `.json` e `.txt`;
- arquivo de glossário externo em `.json` ou `.csv`;
- validação automática de cabeçalhos `l_...:`;
- comparação de placeholders por linha em relatório separado;
- opção de salvar um log detalhado por arquivo;
- processamento paralelo com cuidado para não sobrecarregar o Ollama.

---

## 23. Checklist rápido de uso

1. Instalar Ollama.
2. Baixar o modelo:

```powershell
ollama pull qwen3:8b
```

3. Criar pasta:

```powershell
mkdir C:\traducao-llm
cd C:\traducao-llm
mkdir entrada
mkdir saida
```

4. Colocar `translate_yml_ollama_v3.py` em:

```text
C:\traducao-llm\
```

5. Colocar arquivos `.yml` em:

```text
C:\traducao-llm\entrada\
```

6. Rodar:

```powershell
py .\translate_yml_ollama_v3.py --input .\entrada --output .\saida --model qwen3:8b --temperature 0 --max-chars 3000 --num-ctx 32768 --retries 5
```

7. Revisar arquivos em:

```text
C:\traducao-llm\saida\
```

8. Procurar marcadores temporários que não deveriam existir:

```powershell
Select-String -Path .\saida\*.yml -Pattern "§KEEP" -Recurse
```

9. Copiar a saída revisada para o mod/projeto final.

---

## 24. Resumo para outra IA

Este é um projeto de tradução local de arquivos `.yml` usando Ollama. O script recomendado é `translate_yml_ollama_v3.py`. Ele não sobrescreve os arquivos originais. Ele lê arquivos de entrada, extrai textos entre aspas, mascara tokens técnicos usando marcadores como `§KEEP000§`, envia os textos mascarados em lotes para um LLM local, recebe traduções em JSON estruturado, valida IDs e quantidades, restaura os tokens originais, valida que placeholders/tags/variáveis foram preservados, substitui os textos no arquivo original em memória e salva a versão traduzida em uma pasta de saída. O foco é traduzir textos humanos de localização de jogos para português do Brasil, mantendo intactos chaves, variáveis, placeholders e formatação técnica.

O comando mais seguro para começar é:

```powershell
py .\translate_yml_ollama_v3.py --input .\entrada --output .\saida --model qwen3:8b --temperature 0 --max-chars 3000 --num-ctx 32768 --retries 5
```

Se falhar, reduzir `--max-chars` para `1500` ou `1000`. Se a qualidade estiver baixa, testar modelo maior. Se houver JSON inválido ou marcador perdido, consultar `.ollama_debug`. Não usar `--no-strict-placeholders` a menos que seja necessário e que a saída vá ser revisada manualmente.

---

## 25. Interface gráfica

O projeto também inclui uma interface gráfica em Tkinter:

```powershell
py .\translate_yml_ollama_gui.py
```

Ela permite configurar entrada, saída, pasta de debug, modelo, idioma alvo, tamanho dos lotes, temperatura, contexto, tentativas e validação rígida de placeholders.

Durante a tradução, a janela mostra:

- progresso geral por arquivos;
- progresso do arquivo atual por lotes;
- nome do arquivo em andamento;
- log em tempo real;
- aba `Erros` com tentativas falhas, mensagens e caminho do arquivo debug quando existir.

Os erros da interface também são salvos em:

```text
.ollama_debug\erros_gui.log
```

Quando o Ollama devolve uma resposta inválida, o conteúdo bruto continua sendo salvo na pasta definida em `Debug`, usando os arquivos `ollama_resposta_invalida_*.txt`.

### 25.1. Falhas repetidas em um lote

Além das novas tentativas, o script agora usa marcadores `§KEEP...§` únicos por linha do arquivo. Isso reduz a chance de o modelo misturar marcadores entre itens diferentes do mesmo lote.

Quando a tentativa inicial falha, o primeiro retry já recebe um feedback curto com o motivo exato da recusa, como marcador extra, marcador ausente, IDs diferentes ou JSON inválido. A resposta inválida completa não é reenviada para evitar que o modelo copie o erro anterior.

Se um lote ainda falhar após todas as tentativas configuradas, ele é dividido automaticamente em lotes menores. O processo tenta traduzir as metades separadamente e continua dividindo se necessário. Se até um item individual falhar, aí o processo é interrompido para evitar salvar uma tradução com placeholders quebrados.

---

## 26. Qualidade e eficiência

### 26.1. Reaproveitamento de textos repetidos

O script deduplica textos idênticos antes de enviar ao Ollama. Se o arquivo tiver a mesma frase repetida várias vezes, ela é traduzida uma única vez e reutilizada nas outras linhas.

Isso melhora:

- velocidade;
- consistência terminológica;
- custo de processamento local;
- chance de resposta JSON válida, porque menos itens são enviados ao modelo.

A estrutura final do arquivo não muda. Todas as linhas originais continuam existindo na saída.

### 26.2. Retry seletivo de textos aparentemente não traduzidos

Depois da tradução normal, o script procura itens que voltaram iguais ao original e parecem ser frases em inglês. Textos curtos, nomes próprios prováveis e trechos quase só técnicos não são tratados como erro automaticamente.

Quando encontra suspeitos, ele reenvia somente esses itens para o Ollama com uma instrução mais direta para traduzir o texto humano. Se ainda sobrarem suspeitos depois desse retry seletivo, o processo continua e gera um relatório em:

```text
.ollama_debug\suspeitos_nao_traduzidos_*.txt
```

Esse relatório serve para revisão manual focada, sem precisar procurar no arquivo inteiro.

### 26.3. Glossário opcional

Para melhorar a qualidade, crie ou edite um arquivo de glossário em `.txt`. O projeto inclui um exemplo:

```text
glossario_exemplo.txt
```

Uso no terminal:

```powershell
py .\translate_yml_ollama_v3.py --input .\entrada --output .\saida --model qwen3:8b --temperature 0 --max-chars 3000 --retries 5 --glossary .\glossario_exemplo.txt
```

Na interface gráfica, selecione o arquivo no campo `Glossário / guia de estilo`.

O glossário pode conter pares simples:

```text
vassal = vassalo
liege = suserano
realm = reino
```

Também pode conter regras de estilo:

```text
Estilo:
- Use português brasileiro natural.
- Evite traduções literais que soem artificiais.
- Preserve o tom medieval/fantasia quando o texto for narrativo.
```
