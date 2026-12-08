import { markup } from "@odoo/owl";

function escapeHtml(str) {
    return String(str || "")
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;")
        .replace(/'/g, "&#39;");
}

function formatInline(escapedText) {
    let out = escapedText;
    // Inline code
    out = out.replace(/`([^`\n]+)`/g, '<code class="o_ai_inline_code">$1</code>');
    // Bold **text**
    out = out.replace(/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>");
    // Italic *text*
    out = out.replace(/(^|[\s(])\*([^*\n]+)\*/g, "$1<em>$2</em>");
    return out;
}

function parseTable(lines, startIdx) {
    const tableLines = [];
    let idx = startIdx;
    while (idx < lines.length && lines[idx].trim().includes("|")) {
        tableLines.push(lines[idx].trim());
        idx++;
    }
    if (tableLines.length < 2) {
        return null;
    }
    const splitRow = (line) =>
        line
            .replace(/^\|/, "")
            .replace(/\|$/, "")
            .split("|")
            .map((c) => c.trim());

    const sepCells = splitRow(tableLines[1]);
    const isSeparator = sepCells.every((c) => /^:?-{2,}:?$/.test(c));
    if (!isSeparator) {
        return null;
    }

    const headers = splitRow(tableLines[0]);
    let html = '<div class="table-responsive my-2"><table class="table table-sm table-bordered o_ai_md_table mb-0"><thead><tr>';
    for (const h of headers) {
        html += `<th>${formatInline(escapeHtml(h))}</th>`;
    }
    html += "</tr></thead><tbody>";
    for (let r = 2; r < tableLines.length; r++) {
        const cells = splitRow(tableLines[r]);
        html += "<tr>";
        for (let c = 0; c < headers.length; c++) {
            html += `<td>${formatInline(escapeHtml(cells[c] || ""))}</td>`;
        }
        html += "</tr>";
    }
    html += "</tbody></table></div>";
    return { html, nextIdx: idx };
}

/**
 * Safely convert assistant Markdown text into Owl markup HTML.
 */
export function renderAiMarkdown(rawText) {
    const src = String(rawText || "").replace(/\r\n/g, "\n");
    if (!src.trim()) {
        return markup("");
    }

    // Extract fenced code blocks cleanly before line-by-line parsing
    const codeBlocks = [];
    const withPlaceholders = src.replace(/```([a-zA-Z0-9_-]*)\n([\s\S]*?)```/g, (_m, lang, code) => {
        const idx = codeBlocks.length;
        codeBlocks.push({ lang: lang || "", code });
        return `\n@@AI_CODE_BLOCK_${idx}@@\n`;
    });

    const lines = withPlaceholders.split("\n");
    const out = [];
    let i = 0;
    let inUl = false;
    let inOl = false;

    const closeLists = () => {
        if (inUl) {
            out.push("</ul>");
            inUl = false;
        }
        if (inOl) {
            out.push("</ol>");
            inOl = false;
        }
    };

    while (i < lines.length) {
        const rawLine = lines[i];
        const trimmed = rawLine.trim();

        const codeMatch = trimmed.match(/^@@AI_CODE_BLOCK_(\d+)@@$/);
        if (codeMatch) {
            closeLists();
            const blk = codeBlocks[parseInt(codeMatch[1], 10)];
            out.push(`<pre class="o_ai_code_block"><code>${escapeHtml(blk.code)}</code></pre>`);
            i++;
            continue;
        }

        if (!trimmed) {
            closeLists();
            i++;
            continue;
        }

        if (/^---+$/.test(trimmed)) {
            closeLists();
            out.push('<hr class="my-2"/>');
            i++;
            continue;
        }

        // Markdown table
        if (trimmed.includes("|") && i + 1 < lines.length && lines[i + 1].includes("-")) {
            const parsedTable = parseTable(lines, i);
            if (parsedTable) {
                closeLists();
                out.push(parsedTable.html);
                i = parsedTable.nextIdx;
                continue;
            }
        }

        const headingMatch = trimmed.match(/^(#{1,4})\s+(.*)$/);
        if (headingMatch) {
            closeLists();
            const level = Math.min(headingMatch[1].length + 2, 6);
            out.push(`<h${level} class="o_ai_md_heading">${formatInline(escapeHtml(headingMatch[2]))}</h${level}>`);
            i++;
            continue;
        }

        const bqMatch = trimmed.match(/^>\s?(.*)$/);
        if (bqMatch) {
            closeLists();
            out.push(`<blockquote class="o_ai_blockquote">${formatInline(escapeHtml(bqMatch[1]))}</blockquote>`);
            i++;
            continue;
        }

        const ulMatch = trimmed.match(/^[-*•]\s+(.*)$/);
        if (ulMatch) {
            if (inOl) {
                out.push("</ol>");
                inOl = false;
            }
            if (!inUl) {
                out.push('<ul class="o_ai_md_list">');
                inUl = true;
            }
            out.push(`<li>${formatInline(escapeHtml(ulMatch[1]))}</li>`);
            i++;
            continue;
        }

        const olMatch = trimmed.match(/^\d+\.\s+(.*)$/);
        if (olMatch) {
            if (inUl) {
                out.push("</ul>");
                inUl = false;
            }
            if (!inOl) {
                out.push('<ol class="o_ai_md_list">');
                inOl = true;
            }
            out.push(`<li>${formatInline(escapeHtml(olMatch[1]))}</li>`);
            i++;
            continue;
        }

        closeLists();
        out.push(`<p class="mb-2">${formatInline(escapeHtml(trimmed))}</p>`);
        i++;
    }

    closeLists();
    return markup(out.join(""));
}
