# Risk fixture (hand-checked)

NAV path: 100, 120, 90, 108, 96

Daily returns:
- 120/100 - 1 = 0.20
- 90/120 - 1 = -0.25
- 108/90 - 1 = 0.20
- 96/108 - 1 = -0.1111111111111111

Mean = (0.20 - 0.25 + 0.20 - 1/9) / 4 = 0.0097222222222222

Sample stdev (n-1) = 0.22691231242677026
Annualized volatility = stdev * sqrt(252) = 3.6021212885989526

Max drawdown: peak 120, trough 90, 90/120 - 1 = -0.25

Sharpe (rf = 0) = (mean / stdev) * sqrt(252) = 0.6801547765075174

Downside deviation (n-1) of min(0, r) = 0.15795113064103689
Sortino = (mean / downside) * sqrt(252) = 0.977109138244664

Cash fixture: deposit 1000, withdrawal 200, interest 5, fee 1 = 804

FX fixture: 100 EUR * 1.10 = 110 USD

Leverage fixture: collateral 10000, debt 4000, maintenance 25 percent
- equity = 6000
- leverage = 10000/6000 = 1.6666...
- LTV = 0.40
- drop to maintenance = 1 - 4000 / (10000 * 0.75) = 0.4666...
