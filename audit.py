from source_a import read_a, prepare
from forecast import rolling, future, scores

if __name__ == "__main__":
    d, m = prepare(*read_a())
    print(d.shape, d.sales.isna().sum(), len(future(d)), m.Case.count())
    print(scores(rolling(d)).to_string(index=False))
