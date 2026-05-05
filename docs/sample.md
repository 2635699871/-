# Python 基础入门

## 变量与数据类型
Python 是动态类型语言，变量可以直接赋值使用。常见数据类型有：
- int（整数）
- float（浮点数）
- str（字符串）
- list（列表）
- dict（字典）

```python
name = "Alice"
age = 25
scores = [85, 90, 78]
info = {"name": "Alice", "age": 25}
```

## 函数定义
使用 def 关键字定义函数，Python 支持默认参数和关键字参数。

```python
def greet(name, greeting="Hello"):
    return f"{greeting}, {name}!"
```

## 类与面向对象
Python 支持面向对象编程，使用 class 关键字定义类。

```python
class Dog:
    def __init__(self, name):
        self.name = name

    def bark(self):
        return f"{self.name} says woof!"
```

## 列表推导式
列表推导式是 Python 的特色语法，可以简洁地生成列表。

```python
squares = [x**2 for x in range(10)]
evens = [x for x in range(20) if x % 2 == 0]
```

## 异常处理
使用 try-except 捕获和处理异常，保证程序健壮性。

```python
try:
    result = 10 / 0
except ZeroDivisionError:
    print("不能除以零")
finally:
    print("清理工作")
```

## 文件操作
Python 的文件操作非常简洁，支持读写和上下文管理器。

```python
with open("data.txt", "r", encoding="utf-8") as f:
    content = f.read()
```
