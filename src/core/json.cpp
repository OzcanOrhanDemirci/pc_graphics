#include "core/json.h"

#include <cstdlib>
#include <fstream>
#include <sstream>

namespace {

struct Reader {
    const char *p, *end;
    std::string error;
    int depth = 0;

    bool fail(const char* what) {
        if (error.empty()) error = what;
        return false;
    }
    void space() {
        while (p < end && (*p == ' ' || *p == '\n' || *p == '\r' || *p == '\t')) ++p;
    }
    static void utf8(unsigned c, std::string& s) {
        if (c < 0x80) s += char(c);
        else if (c < 0x800) s += char(0xC0 | (c >> 6)), s += char(0x80 | (c & 63));
        else if (c < 0x10000) s += char(0xE0 | (c >> 12)), s += char(0x80 | ((c >> 6) & 63)), s += char(0x80 | (c & 63));
        else s += char(0xF0 | (c >> 18)), s += char(0x80 | ((c >> 12) & 63)), s += char(0x80 | ((c >> 6) & 63)), s += char(0x80 | (c & 63));
    }
    bool hex4(unsigned& v) {
        if (end - p < 4) return fail("short \\u");
        v = 0;
        for (int k = 0; k < 4; ++k) {
            const char c = *p++;
            v = v * 16 + unsigned(c >= '0' && c <= '9' ? c - '0' : c >= 'a' && c <= 'f' ? c - 'a' + 10 : c >= 'A' && c <= 'F' ? c - 'A' + 10 : 0);
        }
        return true;
    }
    bool string(std::string& s) {
        ++p;
        while (p < end && *p != '"') {
            if (*p != '\\') {
                s += *p++;
                continue;
            }
            if (++p >= end) return fail("string ends early");
            const char c = *p++;
            switch (c) {
            case 'n': s += '\n'; break;
            case 't': s += '\t'; break;
            case 'r': s += '\r'; break;
            case 'b': s += '\b'; break;
            case 'f': s += '\f'; break;
            case 'u': {
                unsigned v;
                if (!hex4(v)) return false;
                if (v >= 0xD800 && v < 0xDC00 && end - p >= 6 && p[0] == '\\' && p[1] == 'u') {
                    p += 2;
                    unsigned w;
                    if (!hex4(w)) return false;
                    v = 0x10000 + ((v - 0xD800) << 10) + (w - 0xDC00);
                }
                utf8(v, s);
                break;
            }
            default: s += c;
            }
        }
        if (p >= end) return fail("string without an end");
        ++p;
        return true;
    }
    bool value(Json& j) {
        if (++depth > 200) return fail("too deep");
        space();
        if (p >= end) return fail("value missing");
        bool ok = true;
        if (*p == '{') {
            j.type = Json::Type::Object;
            ++p;
            space();
            if (p < end && *p == '}') ++p;
            else
                while (true) {
                    space();
                    if (p >= end || *p != '"') return fail("field name expected");
                    std::string k;
                    if (!string(k)) return false;
                    space();
                    if (p >= end || *p != ':') return fail(": expected");
                    ++p;
                    if (!value(j.fields[k])) return false;
                    space();
                    if (p < end && *p == ',') {
                        ++p;
                        continue;
                    }
                    if (p < end && *p == '}') {
                        ++p;
                        break;
                    }
                    return fail("} expected");
                }
        } else if (*p == '[') {
            j.type = Json::Type::Array;
            ++p;
            space();
            if (p < end && *p == ']') ++p;
            else
                while (true) {
                    j.items.emplace_back();
                    if (!value(j.items.back())) return false;
                    space();
                    if (p < end && *p == ',') {
                        ++p;
                        continue;
                    }
                    if (p < end && *p == ']') {
                        ++p;
                        break;
                    }
                    return fail("] expected");
                }
        } else if (*p == '"') {
            j.type = Json::Type::String;
            ok = string(j.str);
        } else if (*p == 't' || *p == 'f') {
            j.type = Json::Type::Bool;
            j.flag = *p == 't';
            p += j.flag ? 4 : 5;
        } else if (*p == 'n') {
            p += 4;
        } else if (*p == 'N') {
            p += 3;   // Python writes NaN: read as no value
        } else {
            j.type = Json::Type::Number;
            char* e = nullptr;
            j.num = std::strtod(p, &e);
            if (e == p) return fail("unexpected character");
            p = e;
        }
        --depth;
        return ok;
    }
};

const Json kNull;

}   // namespace

const Json& Json::operator[](const std::string& k) const {
    const auto it = fields.find(k);
    return it == fields.end() ? kNull : it->second;
}
const Json& Json::operator[](size_t i) const { return i < items.size() ? items[i] : kNull; }

bool Json::parse(const std::string& text, Json& out, std::string* error) {
    out = Json();
    Reader r{text.c_str(), text.c_str() + text.size(), {}, 0};
    const bool ok = r.value(out);
    if (!ok && error) *error = r.error + " at " + std::to_string(r.p - text.c_str());
    return ok;
}
bool Json::load(const std::string& path, Json& out, std::string* error) {
    std::ifstream in(path, std::ios::binary);
    if (!in) {
        if (error) *error = "cannot read " + path;
        return false;
    }
    std::stringstream ss;
    ss << in.rdbuf();
    return parse(ss.str(), out, error);
}
