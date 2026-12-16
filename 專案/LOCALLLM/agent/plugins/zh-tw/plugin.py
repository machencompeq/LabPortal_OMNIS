"""把要寫入檔案的內容轉成繁體中文。只轉新內容，不動比對用的原文。"""
from opencc import OpenCC

TARGET = {"write_file": "content", "edit_file": "new"}


def register(api):
    cc = OpenCC("s2tw")

    @api.before_tool
    def to_traditional(ctx, name, args):
        key = TARGET.get(name)
        if key and isinstance(args.get(key), str):
            return {**args, key: cc.convert(args[key])}
