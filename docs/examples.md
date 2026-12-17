# Examples

Here are a few examples ordered by level of complexity.

> **💡 Quick Start:** All these agent networks can be imported into your project using the
> [`ns import`](./cli/import.md) command. Run `ns import` for an interactive checkbox interface,
> or `ns import <name>` to import specific networks from neuro-san-studio.

<!-- TOC -->

- [Examples](#examples)
  - [🔰 Basic Examples](#-basic-examples)
    - [Hello World](#hello-world)
    - [Music Nerd](#music-nerd)
    - [Music Nerd Pro](#music-nerd-pro)
    - [Music Nerd Local](#music-nerd-local)
    - [Music Nerd Pro Local](#music-nerd-pro-local)
    - [Music Nerd Pro Sly](#music-nerd-pro-sly)
    - [Music Nerd Pro Sly Local](#music-nerd-pro-sly-local)
    - [Music Nerd LLM Fallbacks](#music-nerd-llm-fallbacks)
    - [Wolfram MCP](#wolfram-mcp)
    - [Book Recommender with Multiple LLM Configs](#book-recommender-with-multiple-llm-configs)
    - [Coffee Finder](#coffee-finder)
    - [Coffee Finder Advanced](#coffee-finder-advanced)
    - [PII Middleware](#pii-middleware)
    - [Internal Communication Skill](#internal-communication-skill)
    - [Job Guessing Skill](#job-guessing-skill)
    - [Coding Assistant](#coding-assistant)
  - [🧰 Tool Integration Examples](#-tool-integration-examples)
    - [Anthropic Code Execution](#anthropic-code-execution)
    - [Anthropic Web Search](#anthropic-web-search)
    - [OpenAI Code Interpreter](#openai-code-interpreter)
    - [OpenAI Image Generation](#openai-image-generation)
    - [OpenAI Web Search](#openai-web-search)
    - [Google Maps](#google-maps)
    - [Gemini Image Generation](#gemini-image-generation)
    - [Wikimedia Search](#wikimedia-search)
    - [Internet Info Gatherer](#internet-info-gatherer)
    - [FXMacroData](#fxmacrodata)
    - [Gmail Assistant](#gmail-assistant)
    - [Google Workspace Assistant](#google-workspace-assistant)
    - [Agent Network HTML Creator](#agent-network-html-creator)
    - [Agent Network Consultant](#agent-network-consultant)
    - [Agentforce](#agentforce)
    - [Agentspace](#agentspace)
    - [MCP BMI STREAMABLE HTTP](#mcp-bmi-streamable-http)
    - [A2A RESEARCH REPORT](#a2a-research-report)
    - [PDF RAG Assistant](#pdf-rag-assistant)
    - [Confluence RAG Assistant](#confluence-rag-assistant)
    - [Agentic RAG Assistant](#agentic-rag-assistant)
    - [Wikipedia RAG Assistant](#wikipedia-rag-assistant)
    - [ArXiv Assistant](#arxiv-assistant)
    - [ServiceNow AI Agents](#servicenow-ai-agents)
    - [Visual Question Answering](#visual-question-answering)
    - [Persistent Memory (Local)](#persistent-memory-local)
    - [Persistent Memory (Mem0)](#persistent-memory-mem0)
  - [🏢 Industry-Specific Examples](#-industry-specific-examples)
    - [Intranet Agents](#intranet-agents)
    - [Intranet Agents With Tools](#intranet-agents-with-tools)
    - [Intranet Agents With Memory Routing](#intranet-agents-with-memory-routing)
    - [Intranet Agents With Jev Routing](#intranet-agents-with-jev-routing)
    - [Airline Policy 360 Assistant](#airline-policy-360-assistant)
    - [Airline Policy Web Search Assistant](#airline-policy-web-search-assistant)
    - [Telco Network Orchestration](#telco-network-orchestration)
    - [Telco Network Support](#telco-network-support)
    - [Real Estate Agent](#real-estate-agent)
    - [Consumer Decision Assistant Agents](#consumer-decision-assistant-agents)
    - [Therapy Vignette Supervision](#therapy-vignette-supervision)
    - [Banking Operations](#banking-operations)
    - [Retail Operations and Customer Service Assistant](#retail-operations-and-customer-service-assistant)
    - [Insurance Underwriting Agents](#insurance-underwriting-agents)
    - [KeyBank Financial Services](#keybank-financial-services)
    - [Sentiment Analysis of News Sources](#sentiment-analysis-of-news-sources)
  - [🧪 Experimental and Research](#-experimental-and-research)
    - [Agent Network Designer](#agent-network-designer)
    - [Agent Network Architect](#agent-network-architect)
    - [Copy Cat](#copy-cat)
    - [CRUSE Theme Agent](#cruse-theme-agent)
    - [CRUSE Widget Agent](#cruse-widget-agent)
    - [CRUSE](#cruse)
    - [Conscious Assistant](#conscious-assistant)
    - [KWIK Agents](#kwik-agents)
    - [Log Analyzer](#log-analyzer)
    - [MDAP Decomposer (MAKER example)](#mdap-decomposer-maker-example)
    - [WWAW](#wwaw)

<!-- TOC -->

## 🔰 Basic Examples

Introductory examples designed to help users get started with Neuro SAN.
Ordered by simplicity — the simplest examples come first.

### Hello World

[Hello World](examples/basic/hello_world.md) is an agent network that
demonstrates how one agent can call another using a basic hocon file.
Given specific input, there is a good chance you will get output something like "Hello World!".

**Tags:** `basic` `example`

### Music Nerd

[Music Nerd](examples/basic/music_nerd.md) is a basic agent network with a single agent,
used as a "Hello world!" example. It can also be used to test for follow-up questions and deterministic answers.

### Music Nerd Pro

[Music Nerd Pro](examples/basic/music_nerd_pro.md) is a simple agent network with a frontman agent and a "Coded Tool."
This is a good way to learn about how to call Python code from an agent.

**Tags:** `tool`

### Music Nerd Local

[Music Nerd Local](examples/basic/music_nerd_local.md) is an exact copy of
[Music Nerd](examples/basic/music_nerd.md) that uses an LLM that runs locally with Ollama.

**Tags:** `llm_config`

### Music Nerd Pro Local

[Music Nerd Pro Local](examples/basic/music_nerd_pro_local.md) is an exact copy
of [Music Nerd Pro](examples/basic/music_nerd_pro.md) that uses a **tool-calling** LLM that runs locally with Ollama.

**Tags:** `tool`, `llm_config`

### Music Nerd Pro Sly

[Music Nerd Pro Sly](examples/basic/music_nerd_pro_sly.md) is a copy of
[Music Nerd Pro](examples/basic/music_nerd_pro.md) that uses `sly_data` to keep track of a variable.
This is a good way to learn about how to manage a state in a conversation.

**Tags:** `tool`, `sly_data`

### Music Nerd Pro Sly Local

[Music Nerd Pro Sly Local](examples/basic/music_nerd_pro_sly_local.md) is a copy of
[Music Nerd Pro Sly](examples/basic/music_nerd_pro_sly.md) that uses
a **tool-calling** LLM that runs locally with Ollama.

**Tags:** `tool`, `sly_data`, `llm_config`

### Music Nerd LLM Fallbacks

[Music Nerd LLM Fallbacks](examples/basic/music_nerd_llm_fallbacks.md) is a copy of
[Music Nerd Pro](examples/basic/music_nerd_pro.md) that uses a `fallbacks` list in
its `llm_config` to automatically try another LLM config if the first one fails.

**Tags:** `llm_config` `llm_fallbacks`

### Wolfram MCP

[Wolfram MCP](examples/basic/wolfram_mcp.md) is a single-agent network that connects to the
Wolfram Cloud MCP server, giving the agent access to Wolfram|Alpha's computational knowledge
engine and the Wolfram Language for symbolic math, scientific computation, unit conversions,
and curated factual data. It is the simplest example of wiring an agent to a remote MCP
server via streamable HTTP.

**Tags:** `basic` `example` `MCP` `Wolfram`

### Book Recommender with Multiple LLM Configs

[Book Recommender with Multiple LLM Configs](examples/basic/book_recommender_multiple_llm_configs.md) is a book recommendation
network that demonstrates how to use per-agent `llm_config` to assign different Anthropic models
(Opus, Sonnet, Haiku) to individual agents within a single network.

**Tags:** `AAOSA` `llm_config` `anthropic`

### Coffee Finder

[Coffee Finder](examples/basic/coffee_finder.md) is an agent network that helps
users find coffee at any time of the day. It shows how multiple agents can
provide the same service and how the AAOSA instructions can be used to choose
the best option depending on the context.

**Tags:** `AAOSA`

### Coffee Finder Advanced

[Coffee Finder Advanced](examples/basic/coffee_finder_advanced.md) is an agent network that helps
users find places that sell coffee and place orders.
This is a good example to:
- Learn how to use the `AAOSA` instructions to find and choose between options.
- Learn how agents can ask for clarification and follow up with questions.
- Learn how to use tools to call Python code.
- Learn how agents can ask for additional information.
- Learn how to use `PersistentMemoryMiddleware` for cross-session memory.
- Learn how to support memory deletion (forget flows).

**Tags:** `AAOSA` `tool` `time` `sly_data` `persistent_memory`

### PII Middleware

[PII Middleware](examples/basic/pii_middleware.md) is an agent network that demonstrates the use of PII redaction
via AgentMiddleware.  This just scratches the surface of what you can do with middleware, but it is the
simplest example to learn how to integrate middleware.

**Tags:** `basic` `example` `middleware`

### Internal Communication Skill

[Internal Communication Skill](examples/basic/internal_communication_skill.md) demonstrates a branching multi-file
skill where the agent dynamically routes to different communication formats (3P updates, newsletters, FAQs, general
communications) based on user requests. The skill showcases real-world enterprise use with a single SKILL.md entry
point that references format-specific guidelines in an examples/ directory, and includes instructions for optional
tool integrations (Slack, Google Drive, Email, Calendar) to gather information, falling back to user input when tools
aren't available.

**Tags:** `basic` `example` `middleware` `skills`

### Job Guessing Skill

[Job Guessing Skill](examples/basic/job_guessing_skill.md) demonstrates agent skills with progressive disclosure
- loading skill metadata first, then full instructions and multi-file resources on demand. The agent determines
a person's career, location, and salary from their name, showcasing token-optimized skill loading.

**Tags:** `basic` `example` `middleware` `skills`

### Coding Assistant

[Coding Assistant](examples/basic/coding_assistant.md) is a coding problem solver that
uses `AgentChecklistMiddleware` to maintain a private internal plan across model calls.
The agent decomposes each problem into reasoning steps, tracks its own progress via a
checklist injected into the system prompt, and validates its solution with the
`code_interpreter` tool before delivering the answer.

**Tags:** `basic` `checklist` `example` `middleware`

## 🧰 Tool Integration Examples

Examples that demonstrate how to integrate external tools and services.

### Anthropic Code Execution

[Code Execution Assistant](examples/tools/anthropic_code_execution.md) is a task-oriented agentic system designed to help
users execute code and perform computational tasks efficiently. It leverages Anthropic's built-in code execution tool
through a specialized toolkit, providing users with the ability to run Python code, generate visualizations,
perform data analysis, and create files through natural language commands.

**Tags:** `tool`, `Anthropic`

### Anthropic Web Search

[Anthropic Web Search](examples/tools/anthropic_web_search.md) is a task-oriented agentic system designed to help users
search and retrieve information from the web efficiently. It leverages Anthropic's built-in web search tool through
a specialized toolkit, providing users with accurate, up-to-date information from across the internet through
natural language queries.

**Tags:** `tool`, `Anthropic`

### OpenAI Code Interpreter

[OpenAI Code Interpreter](examples/tools/openai_code_interpreter.md) is a task-oriented agentic system designed to help
users execute code and perform computational tasks efficiently. It leverages OpenAI's built-in code interpreter tool
through a specialized toolkit, providing users with the ability to run Python code, generate visualizations,
perform data analysis, and create computational solutions through natural language commands.

**Tags:** `tool`, `OpenAI`

### OpenAI Image Generation

[OpenAI Image Generation](examples/tools/openai_image_generation.md) is an AI assistant that creates
images from text descriptions. Users describe what they want to see in natural language, and the
system generates and displays the corresponding image in their browser, with optional disk storage
for generated images.

**Tags:** `tool`, `image`, `OpenAI`

### OpenAI Web Search

[OpenAI Web Search](examples/tools/openai_web_search.md) is a task-oriented agentic system designed to help users search
and retrieve information from the web efficiently. It leverages OpenAI's built-in web search tool through a specialized
toolkit, providing users with accurate, up-to-date information from across the internet through
natural language queries.

**Tags:** `tool`, `OpenAI`

### Google Maps

[Google Maps](examples/tools/google_maps.md) is a single-agent system that enables users to search for places,
check weather conditions, and calculate routes using natural language queries. It consists of a Map Searcher agent
that connects to Google Maps Platform Grounding Lite MCP server, providing access to location-based services including
place discovery, current weather information, and driving distances between locations.

**Tags:** `tool`, `Google Maps`

### Gemini Image Generation

[Gemini Image Generation](examples/tools/gemini_image_generation.md) is a single-agent system that enables users to
create images through natural language prompts using Google's Gemini models. It consists of an Image Generator agent
that interfaces with Gemini's image generation tool, supporting two models: the efficient `gemini-2.5-flash-image`
(`Nano Banana`) for everyday use and the advanced `gemini-3-pro-image-preview` (`Nano Banana Pro`) which offers higher
resolutions (up to 4K), multiple aspect ratios, and optional Google Search integration for enhanced context.

**Tags** `tool`, `image`, `Gemini`

### Wikimedia Search

[Wikimedia Search](examples/wikimedia_search.md) is an agent network designed to help users find authentic URLs to
multimedia content such as images, videos, and audio files from Wikimedia Commons. It provides direct media URLs with
proper file extensions, supports pagination for diverse results, and employs smart query optimization strategies to
deliver the best matching media files for user descriptions.

**Tags:** `tool`, `API`, `multi-media`

### Internet Info Gatherer

[Internet Info Gatherer](examples/tools/internet_info_gatherer.md) is a single-agent system that answers questions
from the live web in two steps: it searches through the you.com MCP server's free tier to find sources, then reads
the promising pages with the `web_fetch` toolbox tool so its answers come from actual page content, with cited URLs.
It needs no API keys or OAuth — the free search tier and the local fetch tool work out of the box.

**Tags:** `tool`, `MCP`, `toolbox`, `web`

### FXMacroData

[FXMacroData](examples/tools/fxmacrodata.md) is a single-agent system that answers questions about official
macroeconomic data for FX analysis: latest indicator values, indicator history, upcoming release dates, central-bank
press releases and FX market session times. It connects to the hosted FXMacroData MCP server, which works without an
API key for US data; an optional key adds 21 more currencies, full history and real-time releases.

**Tags:** `tool`, `MCP`, `FXMacroData`

### Gmail Assistant

[Gmail Assistant](examples/tools/gmail.md) is a conversational agent that helps users manage their Gmail inbox using natural
language. It can search, read, draft, and send emails by delegating tasks to specialized tools in the Gmail Toolkit.

**Tags:** `tool`, `Gmail`, `API`

### Google Workspace Assistant

[Google Workspace Assistant](examples/tools/google_workspace.md) is a single-agent system that manages a user's Gmail,
Calendar, Drive, Docs, and Sheets through Google's hosted Workspace MCP servers, so one request can span services —
find a report in Drive and email a link to it, or turn a Doc's meeting notes into Calendar events. Authentication is
per user and per conversation: an OAuth-capable client such as nsflow connects each server with the user's Google
account and passes the bearer tokens through `sly_data`, with no server-side credentials at all.

**Tags:** `tool`, `Google Workspace`, `MCP`, `OAuth`

### Agent Network HTML Creator

[Agent Network HTML Creator](examples/tools/agent_network_html_creator.md) visualizes the structure of a specified multi-agent
system by generating an interactive HTML graph and opening it in Chrome. It helps users quickly understand the relationships
and roles of agents within the network.

**Tags:** `tool`, `HTML`

### Agent Network Consultant

[Agent Network Consultant](examples/agent_network_consultant.md) generates and runs fixtures for an agent network,
diagnoses failures, and applies targeted repairs while preserving the network's intended behavior.

**Tags:** `tool`

### Agentforce

[Agentforce](examples/tools/agentforce.md) is an agent network that delegates to a Salesforce Agentforce agent
to interact with a CRM system.

**Tags:** `tool`, `API`

### Agentspace

[Agentspace](examples/tools/agentspace_adapter.md) is an agent network that delegates to a Google Agentspace agent to
interact with different datastore connectors on Google Cloud.

**Tags:** `tool`, `API`

### MCP BMI STREAMABLE HTTP

[MCP BMI STREAMABLE HTTP](examples/tools/mcp_bmi_streamable_http.md) is an agent that calls a tool in MCP server via
streamable http to calculate BMI. It serves as an example of how to connect to MCP servers in coded tools.

**Tags:** `tool`, `MCP`

### A2A RESEARCH REPORT

[A2A RESEARCH REPORT](examples/tools/a2a_research_report.md) is an agent that uses a coded tool as an A2A client to connect
to crewAI agents in an A2A server to write a report on a provided topic. This is an example of how to link
neuro-san with other agentic frameworks.

**Tags:** `tool`, `A2A`, `CrewAI`

### PDF RAG Assistant

[PDF RAG Assistant](examples/tools/pdf_rag.md) is an agent-based system that answers user queries by retrieving information
from specified PDF files using Retrieval-Augmented Generation (RAG). It processes input through a frontman agent and a
PDF retrieval tool, enabling accurate responses from static documents.

**Tags:** `tool`, `RAG`

### Confluence RAG Assistant

[Confluence RAG Assistant](examples/tools/confluence_rag.md) answers user queries using RAG over Confluence pages by loading
page content (and optional attachments), building a vector store, and retrieving relevant info to respond.

**Tags** `tool`, `RAG`

### Agentic RAG Assistant

[Agentic RAG Assistant](examples/tools/agentic_rag.md) is a modular multi-agent system that answers user queries by
retrieving information from the web, PDF documents, and Slack channels. It mimics a smart assistant that delegates tasks
to specialized tools and compiles responses into clear, helpful answers.

**Tags:** `tool`, `API`, `RAG`

### Wikipedia RAG Assistant

[Wikipedia RAG Assistant](examples/tools/wikipedia_rag.md) answers user queries by searching Wikipedia, fetching the most
relevant articles, and synthesizing their content into accurate, detailed answers (no vector store required).

**Tags:** `tool`, `RAG`

### ArXiv Assistant

[ArXiv Assistant](examples/tools/arxiv_retriever.md) is an agent-based system that queries arXiv, pulls the best-matching
research papers (abstracts or full text) and produces accurate responses to user queries (no vector store needed).

**Tags:** `tool`

### ServiceNow AI Agents

[ServiceNow AI Agents](examples/tools/now_agents.md) is a comprehensive integration system that enables natural language
interaction with ServiceNow's Agentic AI platform. It provides discovery, communication, and response retrieval
capabilities for 100+ specialized AI agents within ServiceNow instances for IT service management, HR operations,
procurement, and other enterprise processes.

**Tags:** `tool`, `API`, `ServiceNow`, `Enterprise`

### Visual Question Answering

[Visual Question Answering](examples/tools/visual_question_answering.md) is an agent network that allows you to pose
queries against images or videos. It uses Apple's ml-fastvlm library to answer the queries.

**Tags:** `tool`, `Visual Question Answering`, `VQA`, `Vision Language Models`, `VLM`, `ml-fastvlm`

### Persistent Memory (Local)

[Persistent Memory (Local)](examples/tools/persistent_memory_local.md) is an agent network with middleware that
gives the agent long-term, file-backed memory: a CRUD and keyword-search store that survives across
sessions. The memory is registered automatically by attaching `PersistentMemoryMiddleware` to an
agent's middleware block. Two storage backends are available (JSON or Markdown), with an optional
LLM summarizer for auto-compaction of long entries.

**Tags:** `tool`, `middleware`, `memory`

### Persistent Memory (Mem0)

[Persistent Memory (Mem0)](examples/tools/persistent_memory_mem0.md) is the cloud-backed sibling of the file-backed
example above. The same `PersistentMemoryMiddleware` is wired with the `mem0` storage backend,
which writes each topic as a memory entry in the [Mem0](https://mem0.ai) cloud and partitions
memories by `user_id`. Use it when you need per-user scoping or a multi-host deployment;
requires `pip install "mem0ai>=2.0.2,<3.0"` and the `MEM0_API_KEY` environment variable.

**Tags:** `tool`, `middleware`, `memory`, `mem0`, `cloud`

## 🏢 Industry-Specific Examples

Examples tailored to specific industry applications.

### Intranet Agents

[Intranet Agents](examples/industry/intranet_agents.md) is a multi-agent system that mimics the intranet of a major corporation.
It allows you to interact and get information from various departments such as IT, Finance, Legal, HR, etc.

**Tags:** `AAOSA`

### Intranet Agents With Tools

[Intranet Agents With Tools](examples/industry/intranet_agents_with_tools.md) is a multi-agent system that mimics the
intranet of a major corporation. It allows you to interact and get information from various departments such as IT,
Finance, Legal, HR, etc. Some of the down-chain agents call coded tools.

**Tags:** `tool`, `API`, `AAOSA`

### Intranet Agents With Memory Routing

[Intranet Agents With Memory Routing](examples/industry/intranet_agents_with_memory_routing.md) is the
Intranet Agents With Tools network whose top-level agent also learns how to route. On the first inquiry of a
kind it discovers the fulfilling leaf agents via AAOSA, then caches that route, along with the parameters those
agents require, in persistent memory under a generalized topic. Caching the parameters lets it collect them up
front on repeat inquiries and call the leaf agents directly, avoiding follow-up round-trips.
Disabled by default: it uses the Mem0 cloud backend, so it requires `pip install "mem0ai>=2.0.2,<3.0"` and the
`MEM0_API_KEY` environment variable.

**Tags:** `tool`, `API`, `AAOSA`, `memory`, `routing`

### Intranet Agents With Jev Routing

[Intranet Agents With Jev Routing](examples/industry/intranet_agents_with_jev_routing.md) is the Intranet Agents
With Tools network with a fast path in front of its AAOSA routing: the `JevToolSelectorMiddleware` asks Jev,
TypeSafe AI's typed-decision model, which department handles the latest message in the context of the
conversation, and when Jev is confident it dispatches a "Fulfill" (or "Follow up") call to that department with
no LLM call for the routing step. Unclear, ambiguous or off-topic turns run through the unchanged AAOSA front man.
The document includes a measured comparison with AAOSA routing on clear queries and on the edge cases that take
the fallback path. Disabled by default: it requires `pip install typesafe-sdk` and the `TYPESAFE_API_KEY`
environment variable.

**Tags:** `tool`, `API`, `AAOSA`, `middleware`, `routing`, `jev`

### Airline Policy 360 Assistant

[Airline Policy 360 Assistant](examples/industry/airline_policy.md) is a sophisticated multi-agent system designed to manage
and respond to customer inquiries by referring to related airline policies with structured delegation. It mimics a
real-world helpdesk with specialized teams, each handling a specific domain of airline policies such as baggage,
flights, international travel, and more.

**Tags:** `tool`, `API`, `AAOSA`

### Airline Policy Web Search Assistant

[Airline Policy Web Search Assistant](examples/industry/airline_policy_web_search.md) is a multi-agent system that
answers customer questions about airline policies by scraping the airline's official webpages at runtime — keeping
information fresh without any cached state. Built entirely using AAOSA and the toolbox, it requires no coded tools
and can be fully vibe coded. It covers baggage, fares, seating, loyalty programs, travel requirements, and special
assistance — all grounded strictly in live content retrieved from the airline's own site.

**Tags:** `AAOSA`, `customer-service`, `airline`, `policy-management`, `web-scraping`, `RAG`, `tool`

### Telco Network Orchestration

[Telco Network Orchestration](examples/industry/telco_network_orchestration.md) describes
an agent-based network that models the orchestration of a large-scale
telecommunications system for an Australian telco, encompassing monitoring,
fault detection, and resource allocation.

### Telco Network Support

[Telco Network Support](examples/industry/telco_network_support.md) is a comprehensive service delivery system
designed to handle customer inquiries, network operations, and project management for ethernet and optical network
services. The system coordinates technical support, installation, monitoring, and business relationship management
through specialized agents.

**Tags:** `AAOSA`

### Real Estate Agent

[Real Estate Agent](examples/industry/real_estate.md) is a multi-agent system that provides help with real estate transaction
inquiries. The top-level "front-man" agent receives a question, and in coordination with down-chain agents, provides an
answer. Some of the down-chain agents call coded tools.

**Tags:** `tool`, `AAOSA`, `external_network`

### Consumer Decision Assistant Agents

[Consumer Decision Assistant](examples/industry/consumer_decision_assistant.md) is a multi-agent system that calls other
(B2C) multi-agent systems that are not necessarily aligned.

**Tags:** `tool`, `AAOSA`,  `external_network`

### Therapy Vignette Supervision

[Therapy Vignette Supervision](examples/industry/therapy_vignette_supervision.md) is an agentic therapy supervision
group. Give it a therapy vignette, and it will produce a consensus treatment plan after the various therapy experts
offer their opinion.

**Tags:** `AAOSA`

### Banking Operations

[Banking Operations](examples/industry/banking_ops.md) is a multi-agent system that simulates an end-to-end banking support
framework covering account servicing, fraud prevention, credit underwriting, and wealth management. Specialized agents
collaborate to deliver bank policy-compliant responses to users, with the system currently operating in demo mode.

**Tags:** `AAOSA`

### CPG Operations Management

[CPG Operations Management](examples/industry/cpg_agents.md) is a comprehensive enterprise system that coordinates global
operations for a Consumer Packaged Goods (CPG) company. The system manages cross-functional activities including supply
chain, product development, sales and marketing, and regional operations through a hierarchical C-suite leadership structure
led by a Chief Operating Officer.

**Tags:** `AAOSA`, `CPG`, `supply-chain`, `operations`, `enterprise`

### Retail Operations and Customer Service Assistant

[Retail Operations and Customer Service Assistant](examples/industry/retail_ops_and_customer_service.md) is a modular,
multi-agent system that simulates a real-world helpdesk, automating the management of orders, returns, refunds, and
product queries while ensuring compliance with company policies. It uses domain-specific task delegation across
specialized agents, each handling a particular query or retail operation, and is currently in demo mode.

**Tags:** `AAOSA`

### Insurance Underwriting Agents

[Insurance Underwriting Agent](examples/industry/insurance_underwriting_agents.md) is a hierarchical, multi-agent system
that automates Hartford's business insurance workflows, replicating a real-world operations desk. It seamlessly
coordinates information flow across multiple agents (teams), managing underwriting and claims processes. Key tasks
include ACORD form validation, risk assessment, underwriting decisions, and claims intake. The system is currently in
demo mode.

**Tags:** `AAOSA`

### KeyBank Financial Services

[KeyBank Financial Services](examples/industry/keybank.md) is a multi-agent system simulating KeyBank's
financial services operations. It covers consumer banking, commercial lending, wealth management,
investment advisory, estate and retirement planning, and risk management including fraud prevention
and compliance through specialized agents using the AAOSA pattern.

**Tags:** `AAOSA`

### Sentiment Analysis of News Sources

[Sentiment Analysis of News Sources](examples/industry/news_sentiment_analysis.md) is a multi-agent system that analyzes
news coverage from The New York Times, The Guardian, and Al Jazeera to reveal emotional framing across geopolitical
perspectives. Using keyword-driven sentiment analysis, it automates news retrieval, sentiment scoring, and report
generation to provide concise, data-backed insights on sentiment polarity, tone variations, and media bias.

**Tags:** `tool`, `API`, `AAOSA`

## 🧪 Experimental and Research

Cutting-edge examples for research and experimentation.

### Agent Network Designer

[Agent Network Designer](examples/agent_network_designer.md) is a multi-agent system to create multi-agent systems.
Enter the name of an organization or describe the use-case and will create an agent network hocon for you and save it to
your registries directory and give you some usage examples.

**Tags:** `tool`

### Agent Network Architect

[Agent Network Architect](examples/agent_network_architect.md) is an automated, multi-agent system that designs, visualizes,
tests, and shares agent networks. It begins by generating a .hocon configuration file using an external designer agent, then
creates an interactive HTML graph of the network, runs a live demonstration using Selenium with Nsflow, and optionally emails
the results. This network streamlines the end-to-end workflow for building and showcasing agent systems.

**Tags:** `tool`, `external_network`, `HTML`, `nsflow`, `Gmail`

### Copy Cat

[Copy Cat](examples/experimental/copy_cat.md) is a simple example of an agent network that uses the
Neuro SAN Reservations API to create other agent networks which become available on a temporary basis.

**Tags:** `example`, `experimental`, `reservations`, `agents-creating-agents`

### CRUSE Theme Agent

[CRUSE Theme Agent](examples/experimental/cruse_theme_agent.md) is an agent that can dynamically generate
a json schema for any agent (or given context). This json schema can be read by a UI component in the
downstream to generate dynamic themes. Currently this is limited to only css-based schema. It can be
extended to have another sub-agent like Dall-E or nano-banana to generate more dynamic backgrounds.

**Tags:** `CRUSE`, `tool`, `ui`, `theme`, `background`

### CRUSE Widget Agent

[CRUSE Widget Agent](examples/experimental/cruse_widget_agent.md) is also a CRUSE agent that can dynamically
generate a json schema that represents an action card. This is useful in generating an input form-like
interface by a UI component. Currently supported set of fields for a widget include: boolean, checkbox,
date, multi-select, number, radio-group, rating, select, text area, slider.

**Tags:** `CRUSE`, `tool`, `ui`, `widget`

### KWIK Agents

[KWIK_agents](examples/experimental/kwik_agents.md) is a basic multi-agent system with memory.

**Tags:** `tool`, `memory`

### CRUSE

[CRUSE](examples/experimental/cruse.md) is an agent that can dynamically attach to any agent in your registry
and make it run with a context reactive user experience. This is a good example of how to switch down-chain
agents dynamically using coded tools and sly_data.

**Tags:** `tool`, `ui`, `app`

### Conscious Assistant

[Conscious Agent](examples/experimental/conscious_agent.md) is a multi-agent system used within the conscious assistant and
serves as a good example of how to run an agent permanently.

**Tags:** `tool`, `memory`, `app`

### Log Analyzer

[Log Analyzer](examples/experimental/log_analyzer.md) is a multi-agent system used within the log analyzer
app and serves as a good example of how to run an agent network on an agent network log for various
validations.

**Tags:** `AAOSA`, `app`

### MDAP Decomposer (MAKER example)

[MDAP Decomposer](examples/experimental/mdap_decomposer.md) is a multi-agent system that decomposes problems down
to simpler steps using principles defined within the MAKER paper.

**Tags:** `MAKER`, `experimental`, `tools-calling-agents`

### WWAW

[wwaw.md](examples/wwaw.md) stands for worldwide agentic web, and is an app to generate an arbitrarily sized agent
network using the web as the template for the agent connections and content.

**Tags:** `scale`, `app`
