from app.modules.trips.expense_split import balances, settle, split_evenly


def test_shares_always_add_up_to_the_amount():
    assert split_evenly(10000, ["c", "a", "b"]) == {"a": 3334, "b": 3333, "c": 3333}


def test_payer_is_owed_what_others_share():
    net = balances([(90.0, "USD", "ada", ["ada", "bo", "cy"]), (30.0, "USD", "bo", ["ada", "bo"])])["USD"]
    assert net == {"ada": 4500, "bo": -1500, "cy": -3000}
    assert settle(net) == [("cy", "ada", 3000), ("bo", "ada", 1500)]


def test_unshared_costs_create_no_debt_and_currencies_stay_apart():
    net = balances([(50.0, "USD", "ada", None), (1000.0, "NGN", "ada", ["bo"])])
    assert "USD" not in net and net["NGN"] == {"ada": 100000, "bo": -100000}


def test_repayments_clear_every_balance():
    net = {"a": 700, "b": 300, "c": -500, "d": -400, "e": -100}
    left = dict(net)
    for debtor, creditor, amount in settle(net):
        left[debtor] += amount
        left[creditor] -= amount
    assert set(left.values()) == {0}
