// Shared by the offline readers. Copy the structure, never flattened MathML textContent.
function studentText(root, range = null) {
  const tag = node => (node.localName || node.tagName || "").toLowerCase();
  function script(value, upper) {
    if (!value) return "";
    const chars = "0123456789+-−=()";
    const glyphs = upper ? "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁻⁼⁽⁾" : "₀₁₂₃₄₅₆₇₈₉₊₋₋₌₍₎";
    if ([...value].every(ch => chars.includes(ch))) {
      return [...value].map(ch => glyphs[chars.indexOf(ch)]).join("");
    }
    return (upper ? "⁽指数 " : "₍下标 ") + value + (upper ? "⁾" : "₎");
  }
  function math(node) {
    const t = tag(node);
    const nodes = [...node.children];
    const parts = nodes.map(math);
    const [a,b,c] = parts;
    const base = nodes.length && ["mrow", "mfrac", "msup", "msubsup"].includes(tag(nodes[0])) ? "(" + a + ")" : a;
    switch (t) {
      case "none": case "mprescripts": case "mphantom": return "";
      case "mspace": return " ";
      case "mfrac": return a === "1" && b === "2" ? "½" : "((" + a + ")/(" + b + "))";
      case "msqrt": return "√(" + parts.join("") + ")";
      case "mroot": return "根式(次数 " + b + "，被开方数 " + a + ")";
      case "msub": return base + script(b,false);
      case "msup": return base + script(b,true);
      case "msubsup": return base + script(b,false) + script(c,true);
      case "mover": return base + "〔上方 " + b + "〕";
      case "munder": return base + "〔下方 " + b + "〕";
      case "munderover": return base + "〔下限 " + b + "，上限 " + c + "〕";
      case "mtr": return "[" + parts.join(", ") + "]";
      case "mtable": return "[" + parts.join(", ") + "]";
      case "mmultiscripts": {
        let left = "", right = "", pre = false;
        for (let i = 1; i < parts.length;) {
          if (tag(nodes[i]) === "mprescripts") { pre = true; i++; continue; }
          const pair = script(parts[i],false) + script(parts[i+1],true);
          if (pre) left += pair; else right += pair;
          i += 2;
        }
        return left + base + right;
      }
      default: return nodes.length ? parts.join("") : (t === "mtext" ? node.textContent.replace(/\s+/g, " ") : node.textContent.trim());
    }
  }
  function walk(node) {
    if (range && !range.intersectsNode(node)) return "";
    if (node.nodeType === 3) {
      if (!range) return node.nodeValue;
      const start = node === range.startContainer ? range.startOffset : 0;
      const end = node === range.endContainer ? range.endOffset : node.nodeValue.length;
      return node.nodeValue.slice(start, end);
    }
    const cls = node.nodeType === 1 ? (node.getAttribute?.("class") || "").split(/\s+/) : [];
    const isChoiceBtn = tag(node) === "button" && (cls.includes("opt-btn") || cls.includes("nq-opt-btn"));
    if (range && node.nodeType === 1 && (["textarea", "input", "select"].includes(tag(node))
        || (tag(node) === "button" && !isChoiceBtn)
        || window.getComputedStyle(node).display === "none")) return "";
    if (node.hidden || ["script", "style", "template"].includes(tag(node))) return "";
    if (tag(node) === "math") return math(node);
    if (tag(node) === "img") return node.getAttribute("alt") || "";
    if (tag(node) === "details" && !node.open) return "";
    if (tag(node) === "tr") return [...node.children].map(walk).join("\t").trimEnd() + "\n";
    const end = ["p", "br", "li", "div", "h1", "h2", "h3", "h4"].includes(tag(node))
      ? "\n"
      : (cls.includes("opt-key") || cls.includes("nq-key") ? " " : "");
    return [...node.childNodes].map(walk).join("") + end;
  }
  return walk(root).trim();
}

// Read the live selection so hidden answers stay hidden and partial formula
// selections expand to the complete expression instead of losing the denominator.
document.addEventListener("copy", event => {
  const selection = window.getSelection?.();
  if (!event.clipboardData || !selection || selection.isCollapsed || selection.rangeCount !== 1
      || document.activeElement?.matches?.("textarea, input:not([type=range]), [contenteditable]")) return;
  const range = selection.getRangeAt(0);
  const parent = range.commonAncestorContainer;
  const host = parent.nodeType === 1 ? parent : parent.parentElement;
  if (!host) return;
  const formula = host.closest("math");
  if (!formula && ![...host.querySelectorAll("math")].some(node => range.intersectsNode(node))) return;
  const value = studentText(formula || host, range);
  if (value) {
    event.clipboardData.setData("text/plain", value);
    event.preventDefault();
  }
});
