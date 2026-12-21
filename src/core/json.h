// A small JSON reader (objects, arrays, strings with \u escapes to UTF-8, numbers, true/false/null): the metadata the
// project's own scripts write beside their data. Not for hostile input.
#pragma once
#include <map>
#include <string>
#include <vector>

struct Json {
    enum class Type { Null, Bool, Number, String, Array, Object };
    Type type = Type::Null;
    double num = 0.0;
    bool flag = false;
    std::string str;
    std::vector<Json> items;
    std::map<std::string, Json> fields;

    static bool parse(const std::string& text, Json& out, std::string* error = nullptr);
    static bool load(const std::string& path, Json& out, std::string* error = nullptr);

    bool has(const std::string& k) const { return fields.count(k) != 0; }
    const Json& operator[](const std::string& k) const;   // a missing field reads as Null
    const Json& operator[](size_t i) const;
    size_t size() const { return type == Type::Array ? items.size() : fields.size(); }
    double number(double def = 0.0) const { return type == Type::Number ? num : def; }
    std::string text(const std::string& def = "") const { return type == Type::String ? str : def; }
    bool isNull() const { return type == Type::Null; }
};
