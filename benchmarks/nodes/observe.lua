-- SPDX-License-Identifier: GPL-2.0-or-later
local direct = node.direct
local attr = luatexbase.new_attribute("novatex.observed")
local trace = assert(io.open("main.nodes", "w"))
local paragraph, pending = 0, nil

local function before(head)
  assert(not pending)
  paragraph = paragraph + 1
  local first
  for glyph in node.traverse_id(node.id("glyph"), head) do
    first = glyph
    break
  end
  assert(first)
  pending = direct.todirect(first)
  assert(direct.tonode(pending) == first)
  node.set_attribute(first, attr, 100 + paragraph)
  assert(direct.get_attribute(pending, attr) == 100 + paragraph)
  direct.set_attribute(pending, attr, 200 + paragraph)
  assert(node.has_attribute(first, attr) == 200 + paragraph)
  if paragraph == 2 then
    local kern = node.new("kern", 1)
    kern.kern = 22 * 65536 + 1
    head = node.insert_after(head, first, kern)
    assert(direct.getnext(pending) == direct.todirect(kern))
  end
  trace:write("P ", paragraph, " ", pending)
  for disc in node.traverse_id(node.id("disc"), head) do
    trace:write(" D", disc.subtype)
  end
  trace:write("\n")
  return head
end

local function after(head)
  local found = 0
  for line in node.traverse_id(node.id("hlist"), head) do
    trace:write("L ", line.width, " ", line.shift, " ", line.dir,
                " ", line.glue_sign, " ", line.glue_order,
                " ", string.format("%a", line.glue_set))
    for n in node.traverse(line.head) do
      local id = direct.todirect(n)
      assert(direct.tonode(id) == n and direct.getid(id) == n.id)
      if id == pending then
        found = found + 1
        assert(direct.get_attribute(id, attr) == 200 + paragraph)
        assert(node.has_attribute(n, attr) == 200 + paragraph)
        trace:write(" A", 200 + paragraph)
      end
      local kind = node.type(n.id)
      if kind == "glyph" then
        trace:write(" G", n.char, "/", n.width)
      elseif kind == "kern" then
        trace:write(" K", n.kern)
      elseif kind == "glue" then
        trace:write(" S", n.width, "/", n.stretch, "/", n.shrink)
      elseif kind == "dir" then
        trace:write(" R", n.dir)
      else
        trace:write(" ", kind, "/", n.subtype or "-")
      end
    end
    trace:write("\n")
  end
  assert(found == 1)
  pending = nil
  return head
end

luatexbase.add_to_callback("pre_linebreak_filter", before, "novatex.observe.before")
luatexbase.add_to_callback("post_linebreak_filter", after, "novatex.observe.after")

function finish_observation()
  assert(paragraph == 4 and not pending)
  luatexbase.remove_from_callback("pre_linebreak_filter", "novatex.observe.before")
  luatexbase.remove_from_callback("post_linebreak_filter", "novatex.observe.after")
  assert(trace:close())
end
