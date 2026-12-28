from 讀取授權銷量工作簿 import read_a, prepare
from 每週銷量預測 import rolling, future, scores

if __name__ == "__main__":
    d, m = prepare(*read_a())
    print(d.shape, d.sales.isna().sum(), len(future(d)), m.Case.count())
    print(scores(rolling(d)).to_string(index=False))
