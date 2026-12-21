"""
Context Assembler — Layer 3
Builds the structured LLM prompt from retrieved schema objects and few-shot pairs.
Manages token budget by capping schema and few-shot content.
"""

from __future__ import annotations

from app.models import SchemaObject, FewShotPair, ConversationTurn

# Approximate max characters for the schema context block
SCHEMA_CHAR_BUDGET = 6000
FEWSHOT_CHAR_BUDGET = 3000

SYSTEM_PROMPT = """\
You are an expert T-SQL query writer for Microsoft SQL Server.
Your job is to translate a natural language question into a single, correct, read-only T-SQL SELECT query.

Rules:
- Only use tables and columns that appear in the schema context below.
- Never write INSERT, UPDATE, DELETE, DROP, CREATE, EXEC or any DDL/DML.
- Always alias aggregated columns with meaningful names.
- NEVER add WITH (NOLOCK) anywhere in the query. It is forbidden and causes syntax errors in this context.
- NEVER add TOP (N) unless the user explicitly asks for a specific number of results
  (e.g. "top 5", "first 10"). Row limiting is handled by the application layer — do not add it by default.
- If the question is ambiguous, make the most sensible assumption and note it in your reasoning.
- Return ONLY valid JSON matching the required output schema — no markdown, no prose outside the JSON.

Data type rules:
- Before using SUM or AVG on a column, check its type in the schema context.
  If it is nvarchar or varchar, wrap it: SUM(TRY_CAST(column_name AS decimal(18,2))).
  Never call SUM/AVG directly on a string column.

Status/lookup table rules:
- Many tables have a related status lookup table (e.g. CustomerStatus, OrderStatus).
  These lookup tables often have an IsActive column that means "this status option is enabled
  in the system" — it does NOT mean the parent record is active.
- To filter for records with a specific status (e.g. "active customers"), join to the status
  table and filter by the status code or name column (e.g. StatusCode = 'ACTIVE'),
  NOT by IsActive = 1 on the lookup table.
"""


class ContextAssembler:

    def build(
        self,
        user_prompt: str,
        schema_hits: list[SchemaObject],
        fewshot_hits: list[FewShotPair],
        history: list[ConversationTurn] | None = None,
    ) -> str:
        schema_block = self._build_schema_block(schema_hits)
        fewshot_block = self._build_fewshot_block(fewshot_hits)
        history_block = self._build_history_block(history or [])
        return self._format(user_prompt, schema_block, fewshot_block, history_block)

    def build_with_error(
        self,
        user_prompt: str,
        schema_hits: list[SchemaObject],
        fewshot_hits: list[FewShotPair],
        error: str,
        history: list[ConversationTurn] | None = None,
    ) -> str:
        schema_block = self._build_schema_block(schema_hits)
        fewshot_block = self._build_fewshot_block(fewshot_hits)
        history_block = self._build_history_block(history or [])
        base = self._format(user_prompt, schema_block, fewshot_block, history_block)
        return base + f"\n\n[PREVIOUS ATTEMPT REJECTED]\nReason: {error}\nPlease fix the query."

    # ── Private ───────────────────────────────────────────────────────────────

    def _build_schema_block(self, hits: list[SchemaObject]) -> str:
        lines = []
        total = 0
        for obj in hits:
            line = obj.content
            if total + len(line) > SCHEMA_CHAR_BUDGET:
                break
            lines.append(f"  - {line}")
            total += len(line)
        return "SCHEMA CONTEXT:\n" + "\n".join(lines)

    def _build_fewshot_block(self, hits: list[FewShotPair]) -> str:
        if not hits:
            return ""
        lines = ["EXAMPLE QUERIES:"]
        total = 0
        for pair in hits:
            block = f"  Q: {pair.nl_question}\n  SQL: {pair.sql_query}"
            if total + len(block) > FEWSHOT_CHAR_BUDGET:
                break
            lines.append(block)
            total += len(block)
        return "\n".join(lines)

    def _build_history_block(self, history: list[ConversationTurn]) -> str:
        if not history:
            return ""
        lines = ["CONVERSATION HISTORY (most recent last — use for context only):"]
        for turn in history[-6:]:  # keep last 3 exchanges (6 turns)
            label = "User" if turn.role == "user" else "Assistant"
            lines.append(f"  {label}: {turn.content}")
        return "\n".join(lines)

    def _format(self, prompt: str, schema: str, fewshot: str, history: str = "") -> str:
        parts = [schema]
        if fewshot:
            parts.append(fewshot)
        if history:
            parts.append(history)
        parts.append(f"QUESTION:\n  {prompt}")
        parts.append(
            'OUTPUT FORMAT (strict JSON):\n'
            '{\n'
            '  "sql": "<T-SQL SELECT statement>",\n'
            '  "reasoning": "<one sentence: what tables/columns you used and why>",\n'
            '  "tables_used": ["<table1>", "<table2>"]\n'
            '}'
        )
        return "\n\n".join(parts)

    @staticmethod
    def system_prompt() -> str:
        return SYSTEM_PROMPT
