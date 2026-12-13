-- SPDX-License-Identifier: GPL-2.0-or-later
-- Observation only, installed in an independent process for the math fixture.
local totals, calls, start = {}, {}, {}
local function begin(name)
    assert(not start[name])
    start[name] = os.clock()
end
local function finish(name)
    local elapsed = os.clock() - assert(start[name])
    totals[name] = (totals[name] or 0) + elapsed
    calls[name] = (calls[name] or 0) + 1
    start[name] = nil
end
local function time_loader(owner, name)
    local original = assert(owner.loadfont)
    owner.loadfont = function(...)
        -- Attribute recursive entries to their outermost call.
        if start[name] then return original(...) end
        begin(name)
        local result = table.pack(original(...))
        finish(name)
        return table.unpack(result, 1, result.n)
    end
end
time_loader(fonts.definers, "font_load")
time_loader(fonts.handlers.otf.readers, "otf_parse")
local function report()
    assert(not next(start))
    local file = assert(io.open("main.startup", "w"))
    for _,name in ipairs({"font_load","otf_parse","symbols","formula"}) do
        file:write(string.format("%s %d %.0f\n", name, calls[name] or 0, 1e6*(totals[name] or 0)))
    end
    assert(file:close())
end
return { begin=begin, finish=finish, report=report }
