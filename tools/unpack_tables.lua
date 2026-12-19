-- SPDX-License-Identifier: GPL-2.0-or-later
-- Read the restricted table data emitted by this distribution. Never call
-- load, loadfile, require or dofile on a font cache, even a local one.
local f = assert(io.open("font-data.txt", "rb"))
local s = f:read("*a")
f:close()
local pos = 1
local function skip()
  pos = assert(s:match("^%s*()", pos))
end
local function take(token)
  skip()
  if s:sub(pos, pos+#token-1) == token then
    pos = pos + #token
    return true
  end
end
local function value(depth)
  assert(depth < 128)
  if take("{") then
    local t, n = {}, 0
    while not take("}") do
      local k
      if take("[") then
        k = value(depth+1)
        assert((type(k) == "string" or type(k) == "number") and take("]") and take("="))
      else
        n = n+1
        k = n
      end
      assert(t[k] == nil)
      t[k] = value(depth+1)
      if not take(",") then assert(take("}")) break end
    end
    return t
  elseif take('"') then
    local text, nextpos = s:match('^([^"\\\n\r]*)"()', pos)
    pos = assert(nextpos)
    return text
  elseif take("true") then
    return true
  elseif take("false") then
    return false
  end
  local text, nextpos = s:match("^(-?%d+%.?%d*)()", pos)
  pos = assert(nextpos)
  return assert(tonumber(text))
end
assert(take("return"))
local data = value(0)
skip()
assert(pos == #s+1)
local packed = #data.tables
fonts.handlers.otf.readers.unpack(data)
assert(data.tables == nil)
local count, glyphs = 0, 0
for _, glyph in pairs(data.descriptions) do
  glyphs = glyphs + 1
  if glyph.math and glyph.math.kerns then
    for _, v in pairs(glyph.math.kerns) do
      assert(type(v) == "table")
      count = count+1
    end
  end
end
assert(count > 0)
local out = assert(io.open("unpacked.txt", "wb"))
local function less(x,y)
  if type(x) == type(y) then return x < y end
  return type(x) < type(y)
end
-- Encode the entire graph, retaining value types and table sharing.
local objects, total = {}, 0
local function encode(v)
  if type(v) == "table" then
    if objects[v] then out:write("@", objects[v], ";") return end
    total = total+1
    objects[v] = total
    local keys = {}
    for k in pairs(v) do keys[#keys+1] = k end
    table.sort(keys,less)
    out:write("{")
    for _, k in ipairs(keys) do encode(k) encode(v[k]) end
    out:write("}")
  elseif type(v) == "string" then
    out:write("s", #v, ":", v)
  elseif type(v) == "number" then
    out:write(math.type(v) == "integer" and "i" .. tostring(v) or "f" .. string.format("%a",v), ";")
  else
    assert(type(v) == "boolean")
    out:write(v and "T" or "F")
  end
end
encode(data)
out:close()
texio.write_nl("term and log", string.format("NVUNPACK %d %d %d %d",packed,glyphs,count,total))
