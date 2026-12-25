def fib(n: int) -> int:
    if n <= 2:
        return 2
    res =  fib(n-1) + fib(n-2)
    print("res is ")
    print(res)
    return res


fib(10)