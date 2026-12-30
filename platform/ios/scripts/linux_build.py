#!/usr/bin/env python3
"""MapLibre.framework for iPhones (arm64, Metal) built on Linux, without Xcode nor Bazel.

For trying a change on a phone in minutes; the releases are the workflow's (liverain-release.yml).
The file lists are Bazel's own (bazel/core.bzl, platform/*/bazel/files.bzl), the flags Bazel's.

Needs: the Darwin SDK of `xtool setup` (~/.config/swiftpm/swift-sdks/darwin.artifactbundle), a clang
and ld64.lld (swiftly's toolchain), node (npm install --no-save ejs csscolorparser lodash), ninja,
the submodules, and a released framework for its resources (Assets.car, *.lproj).

    linux_build.py --base <a released MapLibre.framework> [--out build-linux-ios] [-j 6]

Writes <out>/MapLibre.xcframework (device alone).
"""
import argparse, glob, os, pathlib, plistlib, shutil, subprocess, sys

ROOT = pathlib.Path(__file__).resolve().parents[3]
HOME = pathlib.Path.home()

p = argparse.ArgumentParser()
p.add_argument("--base", required=True, type=pathlib.Path)
p.add_argument("--out", default=ROOT / "build-linux-ios", type=pathlib.Path)
p.add_argument("--sdk-bundle", default=HOME / ".config/swiftpm/swift-sdks/darwin.artifactbundle", type=pathlib.Path)
p.add_argument("--toolchain", default=None, type=pathlib.Path, help="a directory with clang and ld64.lld")
p.add_argument("--ninja", default=shutil.which("ninja") or "ninja")
p.add_argument("-j", default="2")
p.add_argument("--lto", action="store_true", help="thin LTO as the releases: slower, much more memory")
p.add_argument("--configure", action="store_true", help="write build.ninja alone")
a = p.parse_args()
out = a.out.resolve()
gen = out / "gen"
gen.mkdir(parents=True, exist_ok=True)

if a.toolchain is None:
    found = sorted((HOME / ".local/share/swiftly/toolchains").glob("*/usr/bin"))
    a.toolchain = found[-1] if found else pathlib.Path("/usr/bin")
dev = a.sdk_bundle / "Developer"
sdk = dev / "Platforms/iPhoneOS.platform/Developer/SDKs/iPhoneOS.sdk"
rt = next((dev / "Toolchains/XcodeDefault.xctoolchain/usr/lib/clang").glob("*/lib/darwin/libclang_rt.ios.a"))


def bzl(path):
    # (a select: its Metal or default branch; a glob: what it matches from the file's package)
    def select(d):
        return next((v for k, v in d.items() if "metal" in k or "ios" in k), d.get("//conditions:default", []))

    base = (ROOT / path).parents[1]

    def globbed(include, exclude=(), **_):
        return sorted({os.path.relpath(f, base) for g in include for f in glob.glob(str(base / g), recursive=True)} - set(exclude))

    env = {"select": select, "glob": globbed}
    exec("\n".join(l for l in (ROOT / path).read_text().splitlines() if not l.startswith("load(")), env)
    return env


def run(*cmd, **kw):
    subprocess.run([str(c) for c in cmd], check=True, **kw)


# ---- the generated code ----
run("node", "scripts/generate-style-code.mjs", "--out", gen, cwd=ROOT)
run("node", "shaders/generate_shader_code.mjs", "--out", gen, cwd=ROOT)
run("node", "platform/darwin/scripts/generate-style-code.mjs", "--out", gen, cwd=ROOT)

core, ios, darwin = bzl("bazel/core.bzl"), bzl("platform/ios/bazel/files.bzl"), bzl("platform/darwin/bazel/files.bzl")


def at(rel, base=""):
    """A listed file: in the tree, else generated"""
    f = ROOT / base / rel
    if f.exists():
        return f
    g = gen / base / rel
    if g.exists():
        return g
    sys.exit(f"missing: {base}/{rel}")


# ---- the public headers, the umbrella ----
headers = out / "Headers"
headers.mkdir(exist_ok=True)
public = [at(h, "platform/ios") for h in ios["MLN_IOS_SDK_HEADERS"]]
public += [at(h, "platform/darwin") for h in darwin["MLN_DARWIN_OBJC_HEADERS"] + darwin["MLN_GENERATED_DARWIN_STYLE_PUBLIC_HEADERS"]]


def put(f, text):
    if not f.exists() or f.read_text() != text:
        f.write_text(text)


put(headers / "MLNDefines.h", "#define MLN_RENDER_BACKEND_METAL 1\n")
for h in public:
    put(headers / h.name, h.read_text())
put(headers / "MapLibre.h", "".join(f'#import "{n}"\n' for n in ["MLNDefines.h"] + [h.name for h in public]))
umbrella = out / "umbrella"
umbrella.mkdir(exist_ok=True)
for n in ("MapLibre.h", "MLNDefines.h"):
    put(umbrella / n, (headers / n).read_text())

# ---- the flags (bazel/flags.bzl) ----
V = ROOT / "vendor"
B = V / "maplibre-native-base"
MLT = V / "maplibre-tile-spec/cpp"
includes = [gen / "include", gen / "src", gen, ROOT / "include", ROOT / "src", ROOT / "platform/default/include",
            ROOT / "platform/darwin/include", ROOT / "platform/darwin/src", gen / "platform/darwin/src", ROOT / "platform/ios/src",
            ROOT / "platform/ios/vendor/SMCalloutView", umbrella, V / "metal-cpp", B / "include", MLT / "include", V / "freetype/include", V / "harfbuzz/src"]
includes += [B / f"deps/{d}/include" for d in ("cheap-ruler-cpp", "geojson.hpp", "geojson-vt-cpp", "geometry.hpp", "pixelmatch-cpp", "shelf-pack-cpp", "variant")]
includes += [V / d for d in ("boost/include", "earcut.hpp/include", "eternal/include", "expected-lite/include", "parsedate", "PMTiles/cpp", "polylabel/include",
                             "protozero/include", "rapidjson/include", "supercluster/include", "kdbush.hpp/include", "unique_resource", "unordered_dense/include",
                             "vector-tile/include", "wagyu/include", "icu/include", "csscolorparser")]
defines = ["MLN_WITH_GLOBE=1", "MLN_RENDER_BACKEND_METAL=1", "GLES_SILENCE_DEPRECATION=1", "GL_SILENCE_DEPRECATION=1", "MLN_TEXT_SHAPING_HARFBUZZ=1",
           'MLN_VERSION_REV=\\"standalone\\"', "RAPIDJSON_HAS_STDSTRING=1", "MLT_WITH_JSON=0", "MBGL_USE_GLES2=1", "MBGL_RENDER_BACKEND_OPENGL=1",
           "MLN_USE_UNORDERED_DENSE", "NDEBUG"]
common = ["-target", "arm64-apple-ios15.5", "-isysroot", str(sdk), "-O3", "-g0", "-fvisibility=hidden", "-ffunction-sections", "-fdata-sections", "-w"]
if a.lto:
    common.append("-flto=thin")
common += [f"-D{d}" for d in defines]
inc = [f"-I{i}" for i in includes]
cpp = ["-std=c++20", "-fexceptions", "-fno-rtti", "-ftemplate-depth=1024", "-stdlib=libc++"]
objc = ["-fobjc-arc", "-fmodules", f"-fmodules-cache-path={out}/modules"]

jobs = []  # (source, rule, extra)
default = ("gfx/headless_backend gfx/headless_frontend map/map_snapshotter platform/time storage/asset_file_source storage/database_file_source "
           "storage/file_source_manager storage/file_source_request storage/local_file_request storage/local_file_source storage/main_resource_loader "
           "storage/mbtiles_file_source storage/offline storage/offline_database storage/offline_download storage/online_file_source storage/pmtiles_file_source "
           "storage/sqlite3 text/bidi util/compression util/filesystem util/i18n util/monotonic_timer util/png_writer util/thread_local util/utf mtl/headless_backend").split()
cxx = [at(f) for k in ("MLN_LAYER_PLUGIN_SOURCE", "MLN_CORE_SOURCE", "MLN_GENERATED_SHADER_SOURCE", "MLN_GENERATED_STYLE_SOURCE", "MLN_DRAWABLES_SOURCE",
                       "MLN_DRAWABLES_MTL_SOURCE", "MLN_SHAPING_HARFBUZZ_SRCS") for f in core[k]]
cxx += [ROOT / f"platform/default/src/mln/{f}.cpp" for f in default]
cxx += [ROOT / "platform/darwin/core/run_loop.cpp", ROOT / "platform/darwin/core/timer.cpp", V / "parsedate/parsedate.cpp"]
cxx += sorted((V / "csscolorparser").rglob("*.cpp")) + sorted((V / "icu/src").glob("*.cpp"))
cxx += [f for f in sorted((MLT / "src/mlt").rglob("*.cpp")) if "/encode/" not in str(f) and f.name != "encoder.cpp"]
cxx = [f for f in dict.fromkeys(cxx) if f.suffix in (".cpp", ".cc")]
for f in cxx:
    extra = [f"-I{MLT}/src", f"-I{MLT}/vendor/fastpfor", f"-I{MLT}/vendor/fastpfor/include"] if str(f).startswith(str(MLT)) else []
    jobs.append((f, "cxx", extra))
fast = [f for f in sorted((MLT / "vendor/fastpfor").rglob("*.cpp")) if not any(x in str(f) for x in ("test", "bench", "example", "unit"))]
fast += [f for f in sorted((MLT / "vendor/fastpfor").rglob("*.c")) if not any(x in str(f) for x in ("test", "bench", "example", "unit"))]
for f in fast:
    jobs.append((f, "cxx" if f.suffix == ".cpp" else "cc", [f"-I{MLT}/vendor/fastpfor", f"-I{MLT}/vendor/fastpfor/include", f"-I{MLT}/vendor/fastpfor/headers"]))
jobs.append((V / "harfbuzz/src/harfbuzz.cc", "cxx", ["-DHAVE_OT", "-DHAVE_FREETYPE", "-DHB_TINY", "-frtti"]))
ftdefs = ["-DFT_CONFIG_OPTION_SYSTEM_ZLIB", "'-DFT_CONFIG_CONFIG_H=<ftconfig.h>'", "-DFT2_BUILD_LIBRARY", "'-DFT_CONFIG_MODULES_H=<ftmodule.h>'",
          "-DHAVE_UNISTD_H=1", "-DHAVE_FCNTL_H=1", "-DHAVE_STDINT_H=1", f"-I{V}/freetype/include/freetype/config"]
vtext = (ROOT / "vendor/BUILD.bazel").read_text()
i = vtext.index('name = "freetype"')
for line in vtext[i:vtext.index("hdrs", i)].splitlines():
    s = line.strip().strip('",')
    if s.endswith(".c"):
        jobs.append((V / s, "cc", ftdefs))
mm = [ROOT / f"platform/darwin/core/{f}.mm" for f in ("collator", "http_file_source", "image", "local_glyph_rasterizer", "logging_nslog", "nsthread",
                                                      "number_format", "string_nsstring", "async_task")]
mm += [at(f, "platform/darwin") for k in ("MLN_DARWIN_PUBLIC_OBJCPP_SOURCE", "MLN_GENERATED_DARWIN_STYLE_SOURCE") for f in darwin[k]]
mm += [at(f, "platform/ios") for k in ("MLN_IOS_PUBLIC_OBJCPP_SOURCE", "MLN_IOS_PUBLIC_OBJCPP_METAL_SOURCE") for f in ios[k]]
for f in dict.fromkeys(mm):
    if f.suffix == ".mm":
        jobs.append((f, "objcxx", []))
m = [ROOT / "platform/darwin/core/native_apple_interface.m"] + [at(f, "platform/darwin") for f in darwin["MLN_DARWIN_PUBLIC_OBJC_SOURCE"]]
m += [at(f, "platform/ios") for f in ios["MLN_IOS_PUBLIC_OBJC_SOURCE"]] + sorted((ROOT / "platform/ios/vendor/SMCalloutView").glob("*.m"))
for f in dict.fromkeys(m):
    if f.suffix == ".m":
        jobs.append((f, "objc", []))

# ---- ninja ----
frameworks = ("MobileCoreServices Security WebKit CoreGraphics CoreLocation QuartzCore CoreImage MetalKit Metal CoreText ImageIO SystemConfiguration UIKit "
              "Foundation CoreFoundation").split()
# xtool's own ld64.lld: the toolchain's has no iOS
sdkdir_lld = pathlib.Path.home() / ".config/swiftpm/swift-sdks/darwin.artifactbundle/toolset/bin/ld64.lld"
n = [f"cc = {a.toolchain}/clang", "ninja_required_version = 1.10"]
flags = " ".join(f"'{x}'" if "\\" in x else x for x in common)
for rule, more in (("cxx", cpp + inc), ("cc", inc), ("objcxx", cpp + objc + ["-fcxx-modules"] + inc), ("objc", objc + inc)):
    n += [f"rule {rule}", f"  command = $cc {flags} {' '.join(more)} $extra -MD -MF $out.d -c $in -o $out", "  depfile = $out.d", "  deps = gcc", f"  description = {rule} $in"]
lto = "" if not a.lto else f"-flto=thin -Wl,-cache_path_lto,{out}/lto -Wl,--thinlto-jobs=2"
n += ["rule link", f"  command = $cc -target arm64-apple-ios15.5 -isysroot {sdk} -fuse-ld={sdkdir_lld} {lto} -dynamiclib -nostdlib -ObjC "
      f"-Wl,-dead_strip -Wl,-platform_version,ios,15.5,26.2 -install_name @rpath/MapLibre.framework/MapLibre -Wl,-rpath,@executable_path/Frameworks -Wl,-rpath,@loader_path/Frameworks "
      f"@$out.rsp {' '.join('-framework ' + f for f in frameworks)} -lobjc -lz -lsqlite3 -lc++ -lSystem {rt} -o $out",
      "  rspfile = $out.rsp", "  rspfile_content = $in_newline", "  description = link $out"]
objs = []
for f, rule, extra in jobs:
    rel = os.path.relpath(f, gen if str(f).startswith(str(gen)) else ROOT)
    o = f"obj/{rel}.o"
    objs.append(o)
    n.append(f"build {o}: {rule} {f}")
    if extra:
        n.append(f"  extra = {' '.join(extra)}")
n.append(f"build MapLibre: link {' '.join(objs)}")
n.append("default MapLibre")
put(out / "build.ninja", "\n".join(n) + "\n")
if a.configure:
    sys.exit()
run(a.ninja, "-C", out, "-j", a.j, "-k", "0")

# ---- the framework, the XCFramework ----
xc = out / "MapLibre.xcframework"
fw = xc / "ios-arm64/MapLibre.framework"
if xc.exists():
    shutil.rmtree(xc)
shutil.copytree(a.base, fw, ignore=shutil.ignore_patterns("Headers", "_CodeSignature"))
os.chmod(fw / "MapLibre", 0o755)
shutil.copy(out / "MapLibre", fw / "MapLibre")
shutil.copytree(headers, fw / "Headers")
with open(xc / "Info.plist", "wb") as f:
    plistlib.dump({"AvailableLibraries": [{"BinaryPath": "MapLibre.framework/MapLibre", "LibraryIdentifier": "ios-arm64", "LibraryPath": "MapLibre.framework",
                                           "SupportedArchitectures": ["arm64"], "SupportedPlatform": "ios"}],
                   "CFBundlePackageType": "XFWK", "XCFrameworkFormatVersion": "1.0"}, f)
print(xc)
