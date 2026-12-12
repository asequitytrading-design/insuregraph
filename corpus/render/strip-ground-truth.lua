-- Pandoc Lua filter: render a corpus source as a reader would see it, without ground truth.
--
-- The authored source carries machine-readable truth (clause IDs on divs, section IDs on
-- headers, cross-references as #clause-id links). A rendered document must not leak it, or an
-- HTML/DOCX parser in M8 could read the answers instead of recovering them. This filter:
--   * unwraps clause divs (keeps their content, drops id and class);
--   * removes header identifiers;
--   * turns internal links (#...) into their plain visible text ("DD clause 2.1");
--   * adds a visible document-control line from metadata injected by the renderer
--     (doc_number, version_label, effective_label), as real policy documents print one.
-- Visible numbering ("4.1 Waiting period length.") stays: that is what parsers must use.

function Div(el)
  if el.classes:includes("clause") then
    return el.content
  end
end

function Header(el)
  el.identifier = ""
  return el
end

function Link(el)
  if el.target:sub(1, 1) == "#" then
    return el.content
  end
end

function Pandoc(doc)
  local meta = doc.meta
  if meta.doc_number then
    local line = pandoc.utils.stringify(meta.doc_number)
      .. " · " .. pandoc.utils.stringify(meta.version_label)
      .. " · " .. pandoc.utils.stringify(meta.effective_label)
    table.insert(doc.blocks, 1, pandoc.Para({ pandoc.Emph(pandoc.Str(line)) }))
  end
  -- Machine-only front matter must not reach DOCX core properties or HTML <meta> tags.
  for _, key in ipairs({ "doc_id", "version", "doc_type", "synthetic", "doc_number",
                         "version_label", "effective_label" }) do
    meta[key] = nil
  end
  doc.meta = meta
  return doc
end
