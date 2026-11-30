local utils = require "mp.utils"

mp.add_hook("on_load", 50, function()
    local manifest = os.getenv("AF_MUSIC_DISK_ALIASES")
    local file = manifest and io.open(manifest, "r")
    if not file then return end
    local roots = utils.parse_json(file:read("*a"))
    file:close()
    if not roots then return end
    local path = mp.get_property("stream-open-filename", "")
    local windows = package.config:sub(1, 1) == "\\"
    local function comparable(value)
        return windows and value:gsub("\\", "/"):lower() or value
    end
    local name = comparable(path)
    for _, entry in ipairs(roots) do
        local root = comparable(entry[1])
        local prefix = root:sub(-1) == "/" and root or root .. "/"
        if name == root or name:sub(1, #prefix) == prefix then
            if entry[2] == false then
                mp.set_property("stream-open-filename", manifest .. ".unavailable")
            else
                local suffix = path:sub(#prefix + 1)
                local separator = windows and "\\" or "/"
                local target = entry[2]
                if name ~= root and target:sub(-1) ~= separator then target = target .. separator end
                mp.set_property("stream-open-filename", target .. suffix)
            end
            return
        end
    end
end)
