// The text a bug report needs, gathered on the device: what the program is, the platform, the
// game being played and the end of game.log. REPORT A BUG copies it to the clipboard and writes
// diagnostics.txt beside the log, so a reporter can paste it into Discord or attach the file.
// Nothing is sent anywhere from here, and the player's home folder is shortened to "~".
#pragma once
#include <cctype>
#include <cstdio>
#include <cstdlib>
#include <ctime>
#include <filesystem>
#include <fstream>
#include <string>
#include <utility>
#include <vector>

namespace Diagnostics
{
inline std::string& RecordedLog()
{
    static std::string path;
    return path;
}

inline const char* PlatformName()
{
#if defined(__SWITCH__)
    return "Nintendo Switch";
#elif defined(__ANDROID__)
    return "Android";
#elif defined(SSR_IOS) || defined(TARGET_OS_IPHONE)
    return "iOS";
#elif defined(__APPLE__)
    return "macOS";
#elif defined(_WIN32)
    return "Windows";
#else
    return "Linux";
#endif
}

// Said by the platform code that opened the log, so the report reads the same file.
inline void SetLogPath(const std::string& path) { RecordedLog() = path; }

// The log this run writes: set by the platform's own freopen, or found beside the program.
inline std::string FindLog(const std::string& baseDir)
{
    namespace fs = std::filesystem;
    if (!RecordedLog().empty()) return RecordedLog();
    std::error_code ec;
    for (const char* name : { "game.log", "log.txt" })
    {
        const fs::path p = fs::u8path(baseDir) / name;
        if (fs::is_regular_file(p, ec)) return p.u8string();
    }
    return (fs::u8path(baseDir) / "game.log").u8string();
}

inline std::string TailLines(const std::string& text, int lines)
{
    if (lines <= 0 || text.empty()) return {};
    std::vector<std::string> all;
    std::size_t pos = 0;
    while (pos < text.size())
    {
        std::size_t nl = text.find('\n', pos);
        if (nl == std::string::npos) nl = text.size();
        std::string line = text.substr(pos, nl - pos);
        if (!line.empty() && line.back() == '\r') line.pop_back();
        all.push_back(std::move(line));
        pos = nl + 1;
    }
    const std::size_t first = all.size() > (std::size_t)lines ? all.size() - (std::size_t)lines : 0;
    std::string out;
    for (std::size_t i = first; i < all.size(); i++)
    {
        out += all[i];
        if (i + 1 < all.size()) out += '\n';
    }
    return out;
}

// Reads the last `lines` lines from an already-open read/write FILE* (e.g. stderr on the
// Switch, where Horizon OS locks a file open for writing against a second open), leaving
// the stream positioned at the end for further writes (#352).
// (A platform whose log is written by a thread of its own (the Switch) sets this: true, everything
// queued written and the writer held off; false, let go. Reading moves the file's position.)
inline void (*LogHold)(bool hold) = nullptr;

inline std::string TailStream(FILE* f, int lines, std::size_t maxBytes = 96 * 1024)
{
    if (!f || lines <= 0) return {};
    std::fflush(f);
    struct Held
    {
        Held() { if (LogHold) LogHold(true); }
        ~Held() { if (LogHold) LogHold(false); }
    } held;
    if (std::fseek(f, 0, SEEK_END) != 0) return {};
    const long size = std::ftell(f);
    if (size <= 0) return {};
    const long start = size > (long)maxBytes ? size - (long)maxBytes : 0;
    if (std::fseek(f, start, SEEK_SET) != 0)
    {
        std::clearerr(f);
        std::fseek(f, 0, SEEK_END);
        return {};
    }
    std::string text((std::size_t)(size - start), '\0');
    const std::size_t got = std::fread(&text[0], 1, text.size(), f);
    text.resize(got);
    std::clearerr(f);
    std::fseek(f, 0, SEEK_END);
    if (start > 0)
    {
        const std::size_t nl = text.find('\n');
        if (nl != std::string::npos) text.erase(0, nl + 1);
    }
    return TailLines(text, lines);
}

// The last `lines` lines of a file, reading at most the end of it (a log can be very long).
inline std::string Tail(const std::string& path, int lines, std::size_t maxBytes = 96 * 1024)
{
    if (lines <= 0) return {};
    std::fflush(stderr);
    std::ifstream in(std::filesystem::u8path(path), std::ios::binary);
    if (!in)
    {
        if (!RecordedLog().empty() && path == RecordedLog()) return TailStream(stderr, lines, maxBytes);
        return {};
    }
    in.seekg(0, std::ios::end);
    const std::streamoff size = in.tellg();
    if (size <= 0)
    {
        if (!RecordedLog().empty() && path == RecordedLog()) return TailStream(stderr, lines, maxBytes);
        return {};
    }
    std::streamoff start = size > (std::streamoff)maxBytes ? size - (std::streamoff)maxBytes : 0;
    if (start > 0)
    {
        in.seekg(start);
        std::string cut;
        std::getline(in, cut); // (the first line was cut in half: drop it)
        start = in.tellg();
        if (start < 0) start = 0;
    }
    in.seekg(start);
    const std::string text((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
    return TailLines(text, lines);
}

// One home folder taken out of `text`, however the path was written: either slash (and doubled
// ones, as in escaped JSON), any letter case, so "C:/Users/James" goes as well as "C:\Users\james".
// Only whole folder names match ("/home/jam" leaves "/home/james" alone), and a home that is just
// a root ("/", "C:\") is skipped, as it would eat every path.
inline void RedactHome(std::string& text, const std::string& home)
{
    std::string h = home;
    while (h.size() > 1 && (h.back() == '/' || h.back() == '\\')) h.pop_back();
    std::size_t letters = 0;
    for (char c : h)
        if (c != '/' && c != '\\' && c != ':') letters++;
    if (letters < 2) return;
    auto lower = [](char c) { return (c >= 'A' && c <= 'Z') ? char(c - 'A' + 'a') : c; };
    auto slash = [](char c) { return c == '/' || c == '\\'; };
    auto nameChar = [](char c) { return (unsigned char)c >= 0x80 || std::isalnum((unsigned char)c) || c == '_' || c == '-' || c == '.'; };
    std::string out;
    out.reserve(text.size());
    std::size_t i = 0;
    while (i < text.size())
    {
        std::size_t t = i, k = 0;
        while (k < h.size() && t < text.size())
        {
            if (slash(h[k]))
            {
                if (!slash(text[t])) break;
                t++;
                if (t < text.size() && slash(text[t])) t++; // (a doubled slash, "\\")
                k++;
            }
            else if (lower(text[t]) == lower(h[k])) { t++; k++; }
            else break;
        }
        const bool before = i == 0 || !nameChar(text[i - 1]) || slash(h[0]);
        if (k == h.size() && before && (t == text.size() || !nameChar(text[t])))
        {
            out += '~';
            i = t;
        }
        else out += text[i++];
    }
    text.swap(out);
}

// A path with the player's own folder taken out, so a public issue does not carry their name.
inline void Redact(std::string& text)
{
    std::vector<std::string> homes;
    for (const char* name : { "HOME", "USERPROFILE" })
        if (const char* h = std::getenv(name); h && *h) homes.push_back(h);
#ifdef _WIN32
    // (C:\Users\name, when USERPROFILE is not set.)
    if (homes.empty())
        if (const char* drive = std::getenv("HOMEDRIVE"))
            if (const char* path = std::getenv("HOMEPATH")) homes.push_back(std::string(drive) + path);
#endif
    for (const std::string& home : homes) RedactHome(text, home);
}

inline std::string Now()
{
    const std::time_t t = std::time(nullptr);
    std::tm tm{};
#ifdef _WIN32
    localtime_s(&tm, &t);
#else
    localtime_r(&t, &tm);
#endif
    char text[32] = {};
    std::strftime(text, sizeof text, "%Y-%m-%d %H:%M:%S", &tm);
    return text;
}

// The whole report. `fields` are the caller's lines (version, platform, game, settings...).
inline std::string Build(const std::string& logPath, const std::vector<std::pair<std::string, std::string>>& fields,
                         int lines = 200)
{
    std::string out = "Pokemon Fulldex diagnostics\n";
    out += "generated: " + Now() + "\n";
    for (const auto& field : fields)
        if (!field.first.empty() && !field.second.empty()) out += field.first + ": " + field.second + "\n";
    out += "log: " + logPath + "\n";
    out += "--- last " + std::to_string(lines) + " log lines ---\n";
    const std::string tail = Tail(logPath, lines);
    out += tail.empty() ? "(the log is empty or not there yet)\n" : tail;
    if (out.empty() || out.back() != '\n') out += '\n';
    {
        // (After quitting a game back to the launcher, that session's log is kept as
        // game-previous.log beside game.log; include it so Report A Bug from the launcher
        // carries the session that just ran (#352).)
        namespace fs = std::filesystem;
        const fs::path logP = fs::u8path(logPath);
        if (logP.filename() == "game.log")
        {
            const std::string prev = Tail((logP.parent_path() / "game-previous.log").u8string(), lines);
            if (!prev.empty())
            {
                out += "--- last " + std::to_string(lines) + " lines of game-previous.log ---\n" + prev;
                if (out.back() != '\n') out += '\n';
            }
        }
    }
    {
        // (crash.txt: the last time FullDex stopped unexpectedly, with its time made readable.)
        std::ifstream in(std::filesystem::u8path(logPath).parent_path() / "crash.txt", std::ios::binary);
        std::string line, crash;
        while (in && std::getline(in, line))
        {
            if (line == "shown") continue;
            if (line.rfind("time ", 0) == 0)
            {
                const std::time_t t = (std::time_t)std::strtoll(line.c_str() + 5, nullptr, 10);
                char when[64] = "";
                if (const std::tm* tm = std::localtime(&t)) std::strftime(when, sizeof when, "%Y-%m-%d %H:%M:%S", tm);
                line = std::string("time ") + when;
            }
            crash += line + "\n";
        }
        if (!crash.empty()) out += "--- crash.txt (the last unexpected close) ---\n" + crash;
    }
    Redact(out);
    return out;
}

inline std::string Save(const std::string& logPath, const std::string& text)
{
    namespace fs = std::filesystem;
    const fs::path path = fs::u8path(logPath).parent_path() / "diagnostics.txt";
    std::ofstream out(path, std::ios::binary | std::ios::trunc);
    if (!out) return {};
    out.write(text.data(), (std::streamsize)text.size());
    if (!out) return {};
    out.close();
    return path.u8string();
}

// Build, save and copy. Returns the file written (empty if it could not be), and sets `copied`.
// `copy` may be null where the platform has no clipboard: the file is still written.
using CopyFn = bool (*)(const std::string&);
inline std::string Report(const std::string& logPath, const std::vector<std::pair<std::string, std::string>>& fields,
                          CopyFn copy, bool& copied, int lines = 200)
{
    const std::string text = Build(logPath, fields, lines);
    const std::string saved = Save(logPath, text);
    copied = copy && copy(text);
    return saved;
}

} // namespace Diagnostics
