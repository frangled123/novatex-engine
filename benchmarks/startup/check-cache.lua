-- SPDX-License-Identifier: GPL-2.0-or-later
-- Read ONLY the two .lua cache outputs generated in the private first-use jobs.
local function read_cache(path)
    local data = assert(loadfile(path, "t", {}))()
    assert(type(data.tables) == "table")
    fonts.handlers.otf.readers.unpack(data)
    assert(data.tables == nil and type(data.descriptions) == "table")
    return data
end

-- Match all leaves and shared table identities, allowing a bijection of table IDs.
local function equivalent(a, b, forward, reverse)
    if type(a) ~= type(b) then return false end
    if type(a) ~= "table" then
        if type(a) == "number" and math.type(a) ~= math.type(b) then return false end
        return a == b
    end
    if forward[a] or reverse[b] then return forward[a] == b and reverse[b] == a end
    forward[a], reverse[b] = b, a
    for k,v in next,a do
        if not equivalent(v, b[k], forward, reverse) then return false end
    end
    for k in next,b do
        if a[k] == nil then return false end
    end
    return true
end

local left = read_cache("left.lua")
local right = read_cache("right.lua")
assert(equivalent(left, right, {}, {}), "Decoded font data differ")
-- Negative control on a disposable decoded copy, never on the recorded files.
local changed = false
for _,description in next,right.descriptions do
    local kerns = description.math and description.math.kerns
    if kerns then
        for _,list in next,kerns do
            if type(list) == "table" and list[1] and list[1].kern then
                list[1].kern = list[1].kern + 1
                changed = true
                break
            end
        end
    end
    if changed then break end
end
assert(changed and not equivalent(left, right, {}, {}), "Missed changed kern")
texio.write_nl("term and log", "NOVATEX_CACHE_EQUIVALENT")
texio.write_nl("term and log", "")
