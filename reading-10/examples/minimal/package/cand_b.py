import math
N = 32  # port default
h = math.pi / N
s = 0.5 * (math.sin(0) + math.sin(math.pi)) + sum(math.sin(i * h) for i in range(1, N))
print(f"abs_error: {abs(2.0 - h * s):.6e}")
