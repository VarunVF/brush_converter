#pragma author brush_converter
#pragma description ibisPaint brush QR payload (decoded IPBZ body)
#pragma endian big

// Pattern for the *decoded* payload of an ibisPaint brush QR code, i.e.
// zlib.decompress(qr_bytes[8:], -15). It does not parse the QR bytes
// ("IPBZ" + 4 bytes + raw DEFLATE) themselves. Get a .bin with:
//     python ibispaint/diff_qr.py a.png b.png --dump out/
//
// Based on ibispaint-qr-format.md (project notes, 2026-12-18) and 6 real
// "Dip Pen (Hard)" exports, all 413 bytes. Naming convention:
//   plain name    matches real exports
//   *_tentative   a guess, or taken from WhatTheBrush FORMAT.md unverified
//   unknown_XX    not identified; XX is the offset (after the name: name+XX)
// Everything after the name string moves with the name length.

import std.mem;
import std.io;
import std.sys;

// u32 length + that many bytes (seen with length 16 for hashes/ids)
struct Blob {
    u32 length;
    u8 value[length];
} [[format("format_blob")]];

fn format_blob(ref Blob b) {
    str s = "";
    for (u32 i = 0, i < b.length, i = i + 1) {
        s = s + std::format("{:02x}", b.value[i]);
    }
    return s;
};

struct Point {
    float x [[comment("pressure")]];
    float y [[comment("response = 1 - y (per WhatTheBrush, unverified)")]];
};

struct Curve {
    u32 count;
    Point points[count];
};

struct Header {
    u32 version_tentative [[comment("0x01000202 in every export so far")]];
    u32 body_size [[comment("decoded size - 12")]];
    u32 unknown_08 [[comment("0x00020000 in every export so far")]];
    u32 export_counter_tentative [[comment("Rises with each export by the same user: 0x2710 (10000), 0x2713, ... 0x271A")]];
    u32 unknown_10 [[comment("1 in every export so far")]];
};

struct Settings {
    float thickness_px [[comment("Brush size. 3 for Dip Pen (Hard) default; 6.5 and 15 seen after changes")]];
    float max_thickness_px [[comment("30 in every export so far")]];
    float initial_thickness_ratio_tentative [[comment("Name from WhatTheBrush; 0.0 in every export so far")]];
    float unknown_20;
    float opacity_ratio_tentative [[comment("1.0 in every export so far, matches the brush's 100% opacity")]];
    float unknown_28[11] [[comment("0x28-0x53. 0x30 = 0.22; 0x38 is not a plausible float (0xa820121d)")]];
    float unknown_54 [[comment("1.0 normally, 0.5 in the 512px-tip and scribble exports")]];
    float unknown_58[16] [[comment("0x58-0x97. 0x88 = 1.0, rest 0")]];
    float min_thickness_px_tentative [[comment("0.3 in every export so far (WhatTheBrush: minimum thickness)")]];
};

struct Tail {
    u32 unknown_00 [[comment("0")]];
    s32 unknown_04 [[comment("-1")]];
    float unknown_08 [[comment("0.5")]];
    float unknown_0C [[comment("0.05")]];
    float unknown_10 [[comment("5.0")]];
    u8 unknown_14[16] [[comment("all 0 so far")]];
    Blob unknown_id_copy2 [[comment("Same 16 bytes as unknown_id before the name")]];
    u8 unknown_38[27] [[comment("all 0 so far")]];
    u32 unknown_53 [[comment("2 in every export so far")]];
    u8 unknown_57 [[comment("0 so far; the upload ID could also be wider")]];
    u32 tip_upload_id [[comment("Server ID of the brush tip; global counter across all users (0x6F5D10 ... 0x6F6354)")]];
    u8 unknown_5C[8] [[comment("all 0 so far")]];
    float tip_coverage_tentative [[comment("0.688 default tip, 1.0 solid square, 0.284 scribble; maybe fraction of covered pixels")]];
    // WhatTheBrush: thickness curve first, then opacity curve. Their position
    // varies between brushes there; it is fixed in all our exports so far.
    Curve curve1_thickness_tentative;
    Curve curve2_opacity_tentative;
};

struct Payload {
    Header header;
    Settings settings;
    Blob tip_md5 [[comment("MD5 of tip bitmap: RGBA, row-major top-down, R=G=B=255, A = tip alpha. Verified on 3 tips")]];
    Blob unknown_id [[comment("Same in all 6 exports so far (one account). Brush or account id? Not the tip MD5")]];
    u16 name_length;
    char name[name_length] [[comment("Brush name with export timestamp, e.g. 'Dip Pen (Hard) 2026/12/18 20:11'. UTF-8 assumed")]];
    Tail tail;
    u8 unknown_rest[std::mem::size() - 4 - $] [[comment("Unidentified; 9 floats in all our exports: 0, 1, 1, 0, 0, 0, 0.4, 0.4, 0")]];
    s32 trailer [[comment("4 - decoded size")]];
};

Payload payload @ 0x00;

std::assert_warn(payload.header.body_size == std::mem::size() - 12, "body_size != decoded size - 12");
std::assert_warn(payload.trailer == 4 - std::mem::size(), "trailer != 4 - decoded size");
