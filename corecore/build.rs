// build.rs - 在编译时调用 flatc 编译 FlatBuffers schema
//
// 当启用 flatbuffers feature 时，会调用 flatc 将 envelope.fbs 编译为 Rust 代码。

use std::env;
use std::fs;
use std::path::Path;
use std::process::Command;

/// 简单的 flatc 查找器
fn find_flatc() -> Option<String> {
    let candidates = if cfg!(windows) {
        vec![
            "flatc.exe",
            "C:\\flatbuffers\\flatc.exe",
            "C:\\Program Files\\FlatBuffers\\flatc.exe",
        ]
    } else {
        vec![
            "flatc",
            "/usr/bin/flatc",
            "/usr/local/bin/flatc",
            "/opt/flatbuffers/flatc",
        ]
    };

    for candidate in &candidates {
        if Command::new(candidate).arg("--version").output().is_ok() {
            return Some(candidate.to_string());
        }
    }

    if Command::new("flatc").arg("--version").output().is_ok() {
        return Some("flatc".to_string());
    }

    None
}

fn main() {
    let manifest_dir = env::var("CARGO_MANIFEST_DIR").expect("CARGO_MANIFEST_DIR not set");
    let out_dir = env::var("OUT_DIR").expect("OUT_DIR not set");

    println!("cargo:rerun-if-changed=src/envelope.fbs");
    println!("cargo:rerun-if-changed=build.rs");

    let flatbuffers_enabled = env::var("CARGO_FEATURE_FLATBUFFERS").is_ok();
    let generated_file = Path::new(&out_dir).join("envelope_generated.rs");

    if !flatbuffers_enabled {
        // feature 未启用时生成空桩文件，避免 include! 失败
        let stub = "// FlatBuffers feature not enabled - stub file\n";
        fs::write(&generated_file, stub).expect("Failed to write stub file");
        println!("cargo:warning=FlatBuffers feature not enabled, using stub");
        return;
    }

    println!("cargo:warning=FlatBuffers feature enabled, checking for flatc...");

    let flatc = match find_flatc() {
        Some(f) => {
            println!("cargo:warning=Found flatc at: {}", f);
            f
        }
        None => {
            println!(
                "cargo:warning=flatc not found. Installing FlatBuffers:
cargo:warning=  - macOS: brew install flatbuffers
cargo:warning=  - Linux: sudo apt install flatbuffers
cargo:warning=  - Windows: from https://github.com/google/flatbuffers/releases"
            );
            // 生成空桩文件让编译继续
            let stub = "// flatc not found - stub file\n";
            fs::write(&generated_file, stub).expect("Failed to write stub file");
            return;
        }
    };

    let src_dir = Path::new(&manifest_dir).join("src");
    let schema_path = src_dir.join("envelope.fbs");

    // flatc -o OUT_DIR --rust schema.fbs
    let output = Command::new(&flatc)
        .current_dir(&out_dir)
        .args(["-o", &out_dir])
        .args(["--rust", schema_path.to_str().unwrap()])
        .output();

    match output {
        Ok(output) => {
            if output.status.success() {
                println!("cargo:warning=FlatBuffers schema compiled successfully");
            } else {
                let stderr = String::from_utf8_lossy(&output.stderr);
                println!("cargo:warning=flatc failed: {}", stderr);
                // 生成空桩让编译继续
                let stub = "// flatc failed - stub file\n";
                fs::write(&generated_file, stub).expect("Failed to write stub file");
            }
        }
        Err(e) => {
            println!("cargo:warning=Failed to run flatc: {}", e);
            let stub = "// flatc error - stub file\n";
            fs::write(&generated_file, stub).expect("Failed to write stub file");
        }
    }
}
